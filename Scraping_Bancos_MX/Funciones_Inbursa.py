import re
from dataclasses import dataclass
from typing import List, Dict, Optional

from ._pdf import abrir_pdf
from ._tabla_chars import numerar_movimientos, unificar_por_movimiento, unificar_por_top
import pandas as pd

from ._normalizacion import normalizar_columnas_estandar, montos_cero

@montos_cero
def Scrap_Estado_Inbursa(ruta_archivo):
    estado = abrir_pdf(ruta_archivo)
    tabla = analizar_estados(estado)
    tabla2 = analisis_movimientos(tabla)
    return tabla2

def analisis_movimientos(df):
    df = df.copy()
    df = analisis_tipo_movimiento(df)
    df = analisis_contraparte(df)
    df = analisis_institucion_contraparte(df)
    df = analisis_concepto(df)
    df = normalizar_tabla(df)
    return df

def compactar_descripcion(*partes):
    # Une las partes con un solo espacio, quitando '|' sueltos y espacios repetidos
    texto = " ".join(str(parte) for parte in partes if parte is not None)
    texto = texto.replace("|", " ")
    return re.sub(r"\s+", " ", texto).strip()

def normalizar_tabla(df):
    df = df.copy()
    # Concepto (todas las lineas del movimiento) + Origen/Referencia (columna REFERENCIA)
    df["Concepto"] = [
        compactar_descripcion(concepto, origen, origen_extra)
        for concepto, origen, origen_extra in zip(df["Concepto"], df["Origen"], df["OrigenContinuacion"])
    ]
    df = df.drop(['Movimiento', 'OrigenContinuacion'], axis=1)
    return normalizar_columnas_estandar(df)

def _es_spei(texto):
    return bool(re.search("TRANSFERENCIA SPEI", texto) or re.search("DEPOSITO SPEI", texto))

def analisis_concepto(df):
    df["ConceptoMovimiento"] = [t.split("|")[4] if _es_spei(t) else "-" for t in df["Concepto"]]
    return df

def _sin_digitos(texto):
    return ''.join([i for i in texto if not i.isdigit()])

def analisis_institucion_contraparte(df):
    df["InstitucionContraparte"] = [_sin_digitos(t.split("|")[3]) if _es_spei(t) else "-" for t in df["Concepto"]]
    return df


def analisis_contraparte(df):
    df["Contraparte"] = [_sin_digitos(t.split("|")[2]) if _es_spei(t) else "Sin Contraparte" for t in df["Concepto"]]
    return df

def _tipo_movimiento(texto):
    concepto = texto.split("|")[1]
    if re.search("SPEI", concepto) and not re.search("IVA", concepto) and not re.search("COMISION", concepto):
        return "SPEI"
    elif re.search("COMISION SPEI", concepto) and not re.search("IVA", concepto):
        return "COMISION"
    elif re.search("IVA", concepto):
        return "IVACOMISION"
    elif re.search("MX", concepto):
        return "COMPRA"
    return "OTRO"

def analisis_tipo_movimiento(df):
    df["TipoMovimiento"] = [_tipo_movimiento(t) for t in df["Concepto"]]
    return df

def es_encabezado_cuenta(texto):
    """True si la hoja abre una cuenta: cada una (la principal y sus subcuentas de
    inversion) empieza con su propio recuadro "RESUMEN DE SALDOS"."""
    texto = re.sub(r"\s+", "", texto or "")
    return "RESUMENDESALDOS" in texto and "SALDOANTERIOR" in texto


def paginas_cuenta_principal(textos):
    """Cuantas hojas, desde la primera, son de la cuenta principal: hasta antes de
    la hoja que abre la segunda cuenta (todas si solo hay una)."""
    inicios = [i for i, texto in enumerate(textos) if es_encabezado_cuenta(texto)]
    return inicios[1] if len(inicios) > 1 else len(textos)


def analizar_estados(estado):
    df = pd.DataFrame()
    anios = []
    contador = 0
    textos = [pagina.extract_text() or "" for pagina in estado.pages]
    # Solo la cuenta principal; las subcuentas vienen despues y se descartan.
    for pagina, texto in zip(estado.pages[:paginas_cuenta_principal(textos)], textos):
        texto = texto.replace("\n", "")
        texto = texto.replace(" ", "")
        if re.search("FECHAREFERENCIACONCEPTOCARGOSABONOSSALDO", texto) :
                movimientos = extraer_movimientos_pagina(pagina,texto)
                df = pd.concat([df, pd.DataFrame(movimientos)])    
                contador += 1
    df = df.reset_index(drop=True)
    df = unificar_variaciones_altura(df)
    df = incluir_movimientos(df)
    df = unificar_tabla(df)
    
    return df

def unificar_variaciones_altura(df):
    for index, row in df.iterrows():
        if row["Fecha"] == "" and row["Concepto"] == "":
            df.loc[index+1, "Deposito"] = df.loc[index, "Deposito"]
            df.loc[index+1, "Retiro"] = df.loc[index, "Retiro"]
            df.loc[index+1, "Saldo"] = df.loc[index, "Saldo"]
            if df.loc[index+1, "Origen"] == "":
                df.loc[index+1, "Origen"] = df.loc[index, "Origen"]
            df.drop(index, inplace=True)
    for index, row in df.iterrows():
         if row["Fecha"] != "" and row["Concepto"] == "" and row["Origen"] != "":
            df.loc[index, "Concepto"] = df.loc[index-1, "Concepto"]
            df.drop(index-1, inplace=True)

    return df

def extraer_movimientos_pagina(pagina,texto):
    caracteres = pagina.chars
    columnas = agrupar_columnas(caracteres)
    filas = unificar_columnas(columnas)
    filas = eliminar_movimientos_no_deseados(filas)
    return filas

def agrupar_columnas(caracteres):
    # Límites (x1) calibrados contra estados reales; los dos PDFs de muestra
    # usan corrimientos horizontales ligeramente distintos entre sí (parecen
    # de dos versiones/periodos del mismo formato), así que los márgenes
    # aquí son generosos a propósito para cubrir ambos con espacio de sobra.
    columnas = []
    for caracter in caracteres:
        coordenada = (caracter["x1"])
        if coordenada <= 46 and coordenada >= 10:
            columnas.append({"Caracter": caracter["text"], "Top": caracter["top"],"X":caracter["x1"],"Columna": 0})
        elif coordenada <= 100  and coordenada > 46:
            columnas.append({"Caracter": caracter["text"], "Top": caracter["top"],"X":caracter["x1"],"Columna": 1})
        elif coordenada <= 350  and coordenada > 100:
            columnas.append({"Caracter": caracter["text"], "Top": caracter["top"],"X":caracter["x1"],"Columna": 2})
        elif coordenada <= 450  and coordenada > 350:
            columnas.append({"Caracter": caracter["text"], "Top": caracter["top"],"X":caracter["x1"],"Columna": 3})
        elif coordenada <= 515  and coordenada > 450:
            columnas.append({"Caracter": caracter["text"], "Top": caracter["top"],"X":caracter["x1"],"Columna": 4})
        elif coordenada <= 575  and coordenada > 515:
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
            # Columna 3 cae en la posición de CARGOS (= retiro), no de
            # abonos; el código original la etiquetaba "deposito", invirtiendo
            # el signo de cada movimiento.
            retiro = retiro + row["Caracter"]
        elif row["Columna"] == 4:
            # Columna 4 cae en la posición de ABONOS (= deposito).
            deposito = deposito + row["Caracter"]
        elif row["Columna"] == 5:
            saldo = saldo + row["Caracter"]
    fila = {"Fecha": fecha, "Concepto": concepto, "Origen": origen, "Deposito": deposito, "Retiro": retiro, "Saldo": saldo, "Top": top["Top"].max()}
    return fila

def unificar_columnas(columnas):
    filas = []
    # Columna 3 = CARGOS (retiro), columna 4 = ABONOS (deposito); ver unificar_columna.
    for top, (fecha, origen, concepto, retiro, deposito, saldo) in unificar_por_top(columnas, 6):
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
            elif contador_repeticion == 0:
                # Todavía no llegamos al encabezado real de la tabla (estamos
                # en la carátula/resumen que puede compartir página con el
                # detalle); no aplican los filtros de "fin de tabla" de abajo.
                pass
            elif row["Fecha"] != "" and not re.match(r"\w{3}\.\s*\d{2}", row["Fecha"]):
                # Una fila de continuación real de un movimiento siempre tiene
                # Fecha vacía (el texto cae fuera de la columna de fecha); una
                # fila con Fecha no vacía que tampoco es "MES. DD" es el aviso
                # legal / sello digital del CFDI, que se extiende por toda la
                # página y por eso mancha esa columna. Corta desde ahí.
                filas = filas[filas["Top"] < row["Top"]]
            elif len(row["Concepto"]) > 100 and row["Concepto"].count(" ") <= len(row["Concepto"]) // 20:
                # Igual que arriba, pero para el caso en que la fila cae
                # completamente fuera de la columna de fecha (sello digital:
                # cadena larga casi sin espacios; un concepto real los lleva).
                filas = filas[filas["Top"] < row["Top"]]
            elif re.search("BALANCE INICIAL",row["Concepto"]) and index in filas.index:
                filas = filas.drop(index)
    return filas


def incluir_movimientos(df):
    return numerar_movimientos(df, r"\w{3}\.\s*\d{2}")

def unificar_movimiento(df):
    df = df.copy()
    concepto = ""
    origen_extra = []
    for index,fila in df.iterrows():
        concepto = concepto + "|" + fila["Concepto"]
        # Referencia de las filas de continuacion (la primera va en "Origen")
        if index != df.index[0] and fila["Origen"] != "":
            origen_extra.append(fila["Origen"])
    moviemiento = {"Fecha": df.iloc[0,0], "Concepto": concepto, "Origen": df.iloc[0,2], "OrigenContinuacion": " ".join(origen_extra), "Deposito": df.iloc[0,3], "Retiro": df.iloc[0,4], "Saldo": df.iloc[0,5],"Movimiento": df.iloc[0,6]}
    return moviemiento

def unificar_tabla(df):
    return unificar_por_movimiento(df, origen_continuacion=True)

@dataclass
class InbursaExtractor:
    header_regex: str = r"\bFECHA REFERENCIA CONCEPTO CARGOS ABONOS SALDO\b"

    # FECHA DE CORTE 30 Abr 2022  (solo aparece en la primera página)
    corte_date_regex: str = r"FECHA DE CORTE\s+(\d{1,2}\s+\w{3}\.?\s+\d{4})"

    # Movimiento: "ABR 28  12345  CONCEPTO ...  1,234.00  9,999.99"
    # (algunos estados imprimen el mes con punto, "JUN. 09", y saldos negativos, "-8.55")
    movement_pattern: str = (
        r"(?P<date>[A-Z]{3}\.?\s+\d{1,2})\s+"
        r"(?:(?P<ref>\d+)\s+)?"
        r"(?P<concept>.+?)\s+"
        r"(?:(?P<amount>[\d,]+\.\d{2})\s+)?"
        r"(?P<balance>-?[\d,]+\.\d{2})"
        # El saldo cierra la línea: en compras en moneda extranjera el concepto
        # trae otro importe ("... GT 1520.49 GTQ /TC 3,490.50 6,509.50").
        r"(?=[ \t]*(?:\n|$))"
    )

    def extract(self, pdf_path: str) -> pd.DataFrame:
        pages_text = self._read_pdf_text(pdf_path)

        year = self._extract_year_from_first_page(pages_text[0] if pages_text else "")
        if year is None:
            # Si no aparece la fecha de corte, puedes:
            # - levantar error
            # - o dejar el año vacío
            # Aquí lo dejo como error explícito porque tu pipeline depende del año.
            raise ValueError("No se pudo extraer el año: no encontré 'FECHA DE CORTE DD Mmm YYYY' en la primera página.")

        # Solo la cuenta principal; las subcuentas vienen despues y se descartan.
        pages_text = pages_text[:paginas_cuenta_principal(pages_text)]
        movements_pages = self._filter_movement_pages(pages_text)
        movements = self._parse_movements_pages(movements_pages, year=year)

        df = self._to_dataframe(movements)
        df = self._normalize_numeric(df)
        df = self._infer_amount_sign_from_balance(df)
        df = self._add_withdrawals_deposits(df)

        # La fila BALANCE INICIAL solo sirve de saldo previo para inferir el signo del
        # primer movimiento; no es un movimiento, así que no sale en el resultado.
        df = df[~df["descripcion"].str.fullmatch(r"\s*BALANCE INICIAL\s*", case=False)]

        # Mismo esquema que el resto de los bancos: deposito/retiro (0.0 si vacío)
        df = df.rename(columns={"retiros": "retiro", "depositos": "deposito"})
        df[["deposito", "retiro"]] = df[["deposito", "retiro"]].fillna(0.0)
        return df[["fecha", "descripcion", "deposito", "retiro", "saldo"]].reset_index(drop=True)

    # -------------------------
    # Step 1: Read PDF
    # -------------------------
    def _read_pdf_text(self, pdf_path: str) -> List[str]:
        all_text: List[str] = []
        with abrir_pdf(pdf_path) as pdf:
            for page in pdf.pages:
                # x_tolerance=1.5: el día ("12") y la referencia quedan a ~3 pt; con la
                # tolerancia por omisión (3) se pegan en "129876543210" y el movimiento
                # no se reconoce. Dentro de una palabra los glifos van juntos (0 pt).
                all_text.append(page.extract_text(x_tolerance=1.5) or "")
        return all_text

    # -------------------------
    # Step 2: Extract year
    # -------------------------
    def _extract_year_from_first_page(self, first_page_text: str) -> Optional[int]:
        # case-insensitive porque suele venir "Abr" vs "ABR"
        m = re.search(self.corte_date_regex, first_page_text, flags=re.IGNORECASE)
        if not m:
            return None

        corte_date = m.group(1)  # "30 Abr 2022"
        try:
            year = int(corte_date.split()[-1])
            return year
        except Exception:
            return None

    # -------------------------
    # Step 3: Filter movement pages
    # -------------------------
    def _filter_movement_pages(self, pages_text: List[str]) -> List[str]:
        movements_pages: List[str] = []
        for page_text in pages_text:
            if re.search(self.header_regex, page_text or ""):
                movements_pages.append(page_text)
        return movements_pages

    # -------------------------
    # Step 4: Parse movements
    # -------------------------
    def _parse_movements_pages(self, movements_pages: List[str], year: int) -> List[Dict[str, str]]:
        movements: List[Dict[str, str]] = []
        pattern = re.compile(self.movement_pattern)

        for page in movements_pages:
            page = self._unir_dia_partido(self._quitar_cid(page))
            matches = list(pattern.finditer(page))

            for i, match in enumerate(matches):
                # El texto entre este movimiento y el siguiente (o el final de la
                # pagina) es la continuacion de ESTE movimiento, no del siguiente
                if i < len(matches) - 1:
                    between_text = page[match.end():matches[i + 1].start()].strip()
                else:
                    between_text = self._tail_continuation(page[match.end():])

                date_raw = match.group("date") or ""  # "ABR 28"
                date_fixed = self._fix_date(date_raw, year=year)  # "28 ABR 2022"

                ref = match.group("ref") or ""
                concept = match.group("concept") or ""
                amount = match.group("amount") or ""
                balance = match.group("balance") or ""

                descripcion = self._build_description(ref, concept, between_text)

                movements.append(
                    {
                        "fecha": date_fixed,
                        "descripcion": descripcion,
                        "monto": amount,
                        "saldo": balance,
                    }
                )

        return movements

    # "AGO. 1234567890 DEPOSITO SPEI 100.00 1,100.00" + "01 PERSONA EJEMPLO ..." en la
    # línea siguiente: algunos estados imprimen el día debajo del mes (la celda
    # de FECHA se parte en dos renglones).
    _dia_partido = re.compile(
        r"^((?:ENE|FEB|MAR|ABR|MAY|JUN|JUL|AGO|SEP|SET|OCT|NOV|DIC)\.?)[ \t]+"
        r"(?!\d{1,2}(?:[ \t]|$))([^\n]*)(?:[ \t]*\n)+(0?[1-9]|[12]\d|3[01])(?:[ \t]+|(?=\n)|$)",
        re.MULTILINE,
    )

    @staticmethod
    def _quitar_cid(page: str) -> str:
        """Quita los glifos sin Unicode "(cid:N)" (cadena de seguridad impresa junto a
        algunos movimientos): no son texto y pueden caer entre el mes y el día."""
        return re.sub(r"[ \t]*(?:\(cid:\d+\))+", "", page)

    def _unir_dia_partido(self, page: str) -> str:
        """Devuelve el día a la línea del mes: "AGO. ...\n01 resto" -> "AGO. 01 ...\nresto"."""
        return self._dia_partido.sub(lambda m: f"{m.group(1)} {m.group(3)} {m.group(2)}\n", page)

    def _tail_continuation(self, tail: str) -> str:
        """
        Texto que sigue al último movimiento de la página: son las líneas de
        continuación, pero antes del pie (aviso legal / CFDI), que se reconoce
        por ser una línea muy larga o por su encabezado típico.
        """
        lines: List[str] = []
        for line in tail.split("\n"):
            line = line.strip()
            if not line:
                continue
            if len(line) > 100 or re.match(r"(n\s+)?(Si desea|Tipo Comprobante|Página:|Este documento|Tasas expresadas|A partir de|En caso de|Le recordamos|Rendimientos:)", line):
                break
            lines.append(line)
        return " ".join(lines)

    def _fix_date(self, date_raw: str, year: int) -> str:
        """
        Convierte "ABR 28" -> "28/ABR/2022" (dd/MMM/aaaa, igual que BBVA)
        """
        parts = date_raw.split()
        if len(parts) != 2:
            return f"{date_raw} {year}".strip()

        mon, day = parts[0].rstrip("."), parts[1]
        return f"{int(day):02d}/{mon.upper()}/{year}"

    def _build_description(self, ref: str, concept: str, between_text: str) -> str:
        parts = []
        if ref:
            parts.append(ref)
        if concept:
            parts.append(concept)
        if between_text:
            parts.append(between_text)
        return re.sub(r"\s+", " ", " ".join(parts).replace("|", " ")).strip()

    # -------------------------
    # Step 5: DataFrame + numeric
    # -------------------------
    def _to_dataframe(self, movements: List[Dict[str, str]]) -> pd.DataFrame:
        return pd.DataFrame(movements)

    def _normalize_numeric(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()

        # ojo: si "monto" puede ser "" necesitamos astype(str) para no explotar con .str
        df["monto"] = pd.to_numeric(
            df["monto"].astype(str).str.replace(",", "", regex=False),
            errors="coerce",
        )
        df["saldo"] = pd.to_numeric(
            df["saldo"].astype(str).str.replace(",", "", regex=False),
            errors="coerce",
        )
        return df

    # -------------------------
    # Step 6: Infer sign (tu lógica)
    # -------------------------
    def _infer_amount_sign_from_balance(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        if df.empty:
            return df

        saldo_prev = df["saldo"].iloc[0]

        for i in range(1, len(df)):
            saldo_actual = df.at[i, "saldo"]
            monto = df.at[i, "monto"]

            if pd.isna(saldo_prev) or pd.isna(saldo_actual) or pd.isna(monto):
                saldo_prev = saldo_actual
                continue

            if (saldo_actual - saldo_prev) <= 0:
                df.at[i, "monto"] = -abs(monto)
            else:
                df.at[i, "monto"] = abs(monto)

            saldo_prev = saldo_actual

        return df

    # -------------------------
    # Step 7: retiros / depositos
    # -------------------------
    def _add_withdrawals_deposits(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df["retiros"] = df["monto"].apply(lambda x: -x if pd.notna(x) and x < 0 else None)
        df["depositos"] = df["monto"].apply(lambda x: x if pd.notna(x) and x > 0 else None)
        return df



if __name__ == "__main__":
    extractor = InbursaExtractor()
    pdf_path = "/mnt/d/Documentos/Trabajo/Kosmos/OCR-General/Scraping_Bancos_Mx/proto/data/2mS8nfw-EdoCuenta_Inbursaabril2022 (1).pdf"
    movimientos_df = extractor.extract(pdf_path)
    movimientos_df.to_csv("inbursa_movimientos.csv", index=False)
    print(movimientos_df)