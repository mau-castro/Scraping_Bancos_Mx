import re
import time
from typing import Any, Dict, List

from ._pdf import abrir_pdf
import numpy as np
import pandas as pd
from ._normalizacion import montos_cero

@montos_cero
def Scrap_Estado_BBVA(ruta_archivo):
    estado = abrir_pdf(ruta_archivo)
    tabla = analizar_estados(estado)
    tabla2 = analisis_movimientos(tabla)
    tabla2 = tabla2[['Fecha', 'Concepto', 'Origen', 'Deposito', 'Retiro','Saldo']]
    tabla2['descripcion'] = tabla2['Concepto'] + ' ' + tabla2['Origen']
    # Separador único: un espacio (sin '|' de unión de líneas) y sin espacios repetidos
    tabla2['descripcion'] = (tabla2['descripcion'].str.replace('|', ' ', regex=False)
                             .str.replace(r'\s+', ' ', regex=True).str.strip())
    tabla2 = tabla2.drop(['Concepto', 'Origen'], axis=1)
    tabla2.columns = tabla2.columns.str.lower()
    try:
        tabla2['deposito'] = pd.to_numeric(tabla2['deposito'].str.replace(",",""), errors='coerce')
    except:
        print("Error al convertir deposito a numérico")
    try:
        tabla2['retiro'] = pd.to_numeric(tabla2['retiro'].str.replace(",",""), errors='coerce')
    except:
        print("Error al convertir retiro a numérico")
    try:
        tabla2['saldo'] = pd.to_numeric(tabla2['saldo'].str.replace(",",""), errors='coerce')
    except:
        print("Error al convertir saldo a numérico")
    tabla2 = tabla2[['fecha', 'descripcion', 'deposito', 'retiro','saldo']]
    return tabla2

def obtener_coordenadas(pagina):
    caracteres = []
    #Iterar sobre cada caracter
    for caracter in pagina.chars:
        #agregamos a la lista únicamente los datos que nos interesan
        caracteres.append(
            {
                "Texto": caracter["text"], 
                "top": caracter["top"], 
                "bottom": caracter["bottom"], 
                "left": caracter["x0"], 
                "right": caracter["x1"],
                "height": caracter["height"], 
                "width": caracter["width"]
            }
        )
    #Convertimos la lista en un dataframe
    df = pd.DataFrame(caracteres)
    #Ordenamos el dataframe por top
    df = df.sort_values(by=["top"])
    #Redondeamos los valores de top al inmediato superior
    #df["top"] = df["top"].apply(lambda x: round(x,0))
    return df

#Operar linea
def identificar_campos(coordenada):
        if(coordenada) <= 55 and coordenada >= 0:
            return "Oper"
        elif(coordenada) <= 100 and coordenada >= 55:
            return "Fecha"
        elif(coordenada) <= 314 and coordenada >= 100:
            return "Descripcion"
        elif(coordenada) <= 420 and coordenada >= 314:
            return "Cargos"
        elif(coordenada) <= 466 and coordenada >= 420:
            return "Abono"
        elif(coordenada) <= 535 and coordenada > 466:
            # Saldo de operación (el de liquidación, más a la derecha, se ignora)
            return "Saldo"
        else:
            return "-"


def identificar_numero_de_linea(df):
    df = df.copy()  # Avoid modifying the original DataFrame
    # Vectorizado de identificar_campos (mismas condiciones, en el mismo orden)
    right = df["right"]
    df["tipo"] = np.select(
        [
            (right <= 55) & (right >= 0),
            (right <= 100) & (right >= 55),
            (right <= 314) & (right >= 100),
            (right <= 420) & (right >= 314),
            (right <= 466) & (right >= 420),
            (right <= 535) & (right > 466),
        ],
        ["Oper", "Fecha", "Descripcion", "Cargos", "Abono", "Saldo"],
        default="-",
    ).tolist()
    df['prev_top'] = df['top'].shift(1)
    condition = df['top'] > (df['prev_top'] + (df['height'] * 0.7))
    df['linea'] = condition.cumsum().fillna(0).astype(int)
    df.drop('prev_top', axis=1, inplace=True)
    return df

#Identifca que tipo de campo y concatena el texto para obtener la información correspondiente
def scrap_fila(fila):
    # Group by 'tipo' and concatenate 'Texto' for each group
    grouped = fila.groupby("tipo")["Texto"].apply(''.join)
    
    # Extract the concatenated strings, defaulting to empty string if key not present
    oper = grouped.get("Oper", "")
    fecha = grouped.get("Fecha", "")
    descripcion = grouped.get("Descripcion", "")
    cargo = grouped.get("Cargos", "")
    abono = grouped.get("Abono", "")
    saldo = grouped.get("Saldo", "")
    
    return {"Operacion": oper, "Fecha": fecha, "Descripcion": descripcion, "Cargo": cargo, "Abono": abono, "Saldo": saldo}

def scrap_filas(df):
    """Una fila por "linea": texto de cada campo (tipo) concatenado en orden
    de "left". Equivale a ``df.groupby("linea").apply(lambda g:
    scrap_fila(g.sort_values(by=["left"])))`` en una sola pasada; el orden por
    left usa el mismo quicksort de NumPy que ``sort_values``."""
    lineas = df["linea"].astype(int).to_numpy()
    left = df["left"].to_numpy()
    textos = df["Texto"].tolist()
    tipos = df["tipo"].tolist()
    grupos = {}
    for i, linea in enumerate(lineas.tolist()):
        grupos.setdefault(linea, []).append(i)
    filas = []
    for linea in sorted(grupos):
        indices = np.asarray(grupos[linea])
        campos = {}
        for i in indices[np.argsort(left[indices], kind="quicksort")]:
            campos.setdefault(tipos[i], []).append(textos[i])
        campos = {k: "".join(v) for k, v in campos.items()}
        filas.append({"Operacion": campos.get("Oper", ""), "Fecha": campos.get("Fecha", ""),
                      "Descripcion": campos.get("Descripcion", ""), "Cargo": campos.get("Cargos", ""),
                      "Abono": campos.get("Abono", ""), "Saldo": campos.get("Saldo", "")})
    return pd.DataFrame(filas)


def limpiar_primera_pagina(df):
    df = df.copy()
    primeras_filas = True
    for index,row in df.iterrows():
        if re.search(r"\d{1,2}/\w{3}",row["Operacion"]) and primeras_filas:
            df.drop(df.index[:index], inplace=True)
            primeras_filas = False
        if re.search("La GAT ",row["Operacion"]):
        
            df.drop(index, inplace=True)        
        if re.search("BBVA M",row["Operacion"]):
        
            df.drop(index, inplace=True)
        #if re.search("([0-2][0-9]|3[0-1])(\/|-)(0[1-9]|1[0-2])\2(\d{4})"):
            
    return df


def operar_pagina(pagina):
    df = obtener_coordenadas(pagina)
    df = identificar_numero_de_linea(df)
    df = scrap_filas(df)
    return df

def limpiar_ultima_pagina(df):
    df = df.copy()
    ultimas_filas = False
    primeras_filas = True
    for index,row in df.iterrows():
        
        if re.search(r"\d{1,2}/\w{3}",row["Operacion"]) and primeras_filas:
            df.drop(df.index[:index ], inplace=True)
            primeras_filas = False
        if re.search(r"Total de ",row["Operacion"]):
            ultimas_filas = True
        if ultimas_filas:
            df.drop(index, inplace=True)

    return df

# Texto de pie de página (aviso "Estimado Cliente...", GAT, domicilio de BBVA) que
# en la primera página cae entre el último movimiento y el fin de la hoja. Se
# compara sin espacios porque el render parte las palabras entre celdas.
PIE_PAGINA = re.compile(r"^(Estimado|SuEstado|Tambi[eé]nleinformamos|elcualpuede|ConBBVA|LaGAT|BBVAM|Av\.?Paseo)",
                        flags=re.IGNORECASE)

def quitar_pies(df):
    """Elimina las filas de pie de página que quedarían pegadas al último movimiento
    (desde la primera línea de pie hasta la siguiente fila con fecha de operación)."""
    df = df.copy()
    en_pie = False
    for index,row in df.iterrows():
        if re.search(r"\d{1,2}\/\w{3}",row["Operacion"]):
            en_pie = False
        elif PIE_PAGINA.match("".join(row[["Operacion","Fecha","Descripcion"]]).replace(" ","")):
            en_pie = True
        if en_pie:
            df.drop(index, inplace=True)
    return df

def limpiar_paginas(df):
    df = df.copy()
    eliminar_celdas_vacias = True
    for index,row in df.iterrows():
        if re.search(r"\d{1,2}\/\w{3}",row["Operacion"]):
            eliminar_celdas_vacias = False
        if (row["Operacion"] == "" and eliminar_celdas_vacias):
            df.drop(index, inplace=True)

        if not re.search(r"\d{1,2}\/\w{3}",row["Operacion"]) and row["Operacion"] != "":
            df.drop(index, inplace=True)
    return df

def is_number(s):
    try:
        float(s)
        return True
    except ValueError:
        return False
    
def correccion_abono_cargo(df_movimientos):
    # Montos grandes (6+ dígitos) pueden partirse entre las columnas Cargos y
    # Abono porque su primer dígito cae justo en el límite entre ambas. Si
    # ambas columnas tienen un número en la misma línea, es ese mismo monto
    # partido (una línea es cargo o abono, nunca ambos), así que se reúnen.
    if df_movimientos.empty:
        return df_movimientos
    cargos = df_movimientos["Cargo"].tolist()
    abonos = df_movimientos["Abono"].tolist()
    cambio = False
    for i, (cargo, abono) in enumerate(zip(cargos, abonos)):
        if is_number(abono.replace(",", "").replace(" ", "")) and is_number(cargo.replace(",", "").replace(" ", "")):
            abonos[i] = str(cargo) + str(abono)
            cargos[i] = ""
            cambio = True
    if cambio:
        df_movimientos["Abono"] = abonos
        df_movimientos["Cargo"] = cargos
    return df_movimientos

def unificar_tabla(df):
    # Una fila por movimiento (en orden de aparición); equivale a aplicar
    # unificar_movimientos a df[df["Movimiento"] == i] para cada i.
    columnas = list(df.columns)
    filas = list(df.itertuples(index=False, name=None))
    grupos = {}
    for fila, movimiento in zip(filas, df["Movimiento"].tolist()):
        grupos.setdefault(movimiento, []).append(fila)
    return pd.DataFrame([_unificar_filas(grupo, columnas) for grupo in grupos.values()])

def inicializar_movimientos(df_movimientos):
    if df_movimientos.shape[0] == 0:
        df_movimientos["Movimiento"] = 0
        return df_movimientos
    regex = re.compile(r"\d{1,2}\/\w{3}")
    inicia = [1 if regex.search(op) else 0 for op in df_movimientos.iloc[:, 0]]
    df_movimientos["Movimiento"] = np.cumsum(inicia, dtype=np.int64)
    return df_movimientos

def unificar_movimientos(df):
    return _unificar_filas(list(df.itertuples(index=False, name=None)), list(df.columns))

def _unificar_filas(filas, columnas):
    i_fecha = columnas.index("Fecha")
    i_desc = columnas.index("Descripcion")
    i_cargo = columnas.index("Cargo")
    i_abono = columnas.index("Abono")
    i_saldo = columnas.index("Saldo")
    i_mov = columnas.index("Movimiento")
    descripcion = ""
    for pos, fila in enumerate(filas):
        # El texto que empieza a la izquierda de la columna de descripción cae en la celda
        # "Fecha" (código de operación en la 1a línea, p. ej. "CB" + "1 IVA...", o las
        # primeras letras de la línea de continuación, p. ej. "Re" + "f. P0Q6..."), y el
        # que desborda a la derecha cae en Cargo/Abono en las líneas de continuación.
        # Se reconstruye la línea completa en orden de lectura (sin el año agregado).
        izq = re.sub(r"\/\d{4}$", "", fila[i_fecha])
        if pos == 0:
            linea = re.sub(r"^\s*\d{0,2}\/[A-Za-z]{3}", "", izq) + fila[i_desc]
        else:
            der = "".join(c for c in (fila[i_cargo], fila[i_abono])
                          if not re.fullmatch(r"\s*[\d,]+\.\d{2}\s*", c))
            linea = izq + fila[i_desc] + der
        descripcion = descripcion + "|" + linea

    # Todas las líneas de continuación ya van en "Descripcion"
    referencia = ""
    primera = filas[0]
    moviemiento = {"Operacion":primera[0],"Fecha":primera[1],"Descripcion":descripcion,"Referencia":referencia, "Cargo":primera[3],"Abono":primera[4],
                   # El saldo se imprime solo en algunas líneas del movimiento (a veces no en la primera)
                   "Saldo":next((f[i_saldo] for f in filas if str(f[i_saldo]).strip()), ""),"Movimiento":primera[i_mov]}
    return moviemiento

def extraer_fecha_primera_pagina(pagina):
    texto = pagina.extract_text().replace("\n","").replace(" ","")
    periodo = re.findall(r"PeriodoDEL\d{2}\/\d{2}\/\d{4}AL\d{2}\/\d{2}\/\d{4}",texto)[0]
    anio = re.findall(r"\d{2}\/\d{2}\/\d{4}",periodo)[0].split("/")[-1]
    return anio

def incluir_anios(df_movimientos,anio_inicio):
    campo_fecha=0
    df_movimientos = incluir_anio(df_movimientos,anio_inicio,campo_fecha)
    campo_fecha=1
    df_movimientos = incluir_anio(df_movimientos,anio_inicio,campo_fecha)
    return df_movimientos

def incluir_anio(df,anio_inicio,campo_fecha):
    meses = []
    for i in range(0,df.shape[0]):
        operacion =re.findall(r"\d{1,2}\/\w{3}",df.iloc[i,campo_fecha])
        if operacion:
            mes = re.findall(r"\w{3}",operacion[0])
            meses.append(mes)
    try:
        if meses[0][0] == "DIC":
            for i in range(0,df.shape[0]):
                operacion =re.findall(r"DIC",df.iloc[i,campo_fecha])
                if(operacion):
                    df.iloc[i,campo_fecha] += "/" + str(anio_inicio)
                else:
                    df.iloc[i,campo_fecha] += "/" + str(int(anio_inicio)+1)
        else:
            for i in range(0,df.shape[0]):
                df.iloc[i,campo_fecha] += "/" + str(int(anio_inicio))
    except:
        pass
    return df


def analizar_estados(documento):
    movimientos = False
    df_movimientos = pd.DataFrame()
    anio_inicio = ""
    for index, pagina in enumerate(documento.pages):
        # Extraer texto de la página
        texto = pagina.extract_text().replace("\n", "").replace(" ", "")
        
        # Busca coincidencias en el texto para identificar el tipo de pagina y aplicar la función correspondiente a cada uno
        if re.search("DetalledeMovimientosRealizados", texto) and re.search("OPERLIQ", texto):
            movimientos = True
            # Extraer Fecha o Periodo
            df = operar_pagina(pagina)
            df = quitar_pies(limpiar_primera_pagina(df))
            anio_inicio = extraer_fecha_primera_pagina(pagina)
            df = incluir_anios(df, anio_inicio)
            df_movimientos = pd.concat([df_movimientos, df], ignore_index=True)
            continue
        
        elif re.search("TotaldeMovimientos", texto) and re.search("TOTALMOVIMIENTOSCARGOS", texto):
            df = operar_pagina(pagina)
            df = quitar_pies(limpiar_ultima_pagina(df))
            df = incluir_anios(df, anio_inicio)
            df_movimientos = pd.concat([df_movimientos, df], ignore_index=True)
            movimientos = False
            continue
        
        if movimientos:
            df = operar_pagina(pagina)
            df = quitar_pies(limpiar_paginas(df))
            df = incluir_anios(df, anio_inicio)
            df_movimientos = pd.concat([df_movimientos, df], ignore_index=True)
        
    df_movimientos = correccion_abono_cargo(df_movimientos)
    df_movimientos = inicializar_movimientos(df_movimientos)
    df_movimientos = unificar_tabla(df_movimientos)
    
    return df_movimientos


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
    df = df.drop('Fecha', axis=1)
    df = df.rename(columns={"Operacion": "Fecha", "Descripcion": "Concepto", "Referencia": "Origen", "Cargo": "Retiro", "Abono": "Deposito"})
    df = df[['Fecha', 'Concepto', 'Origen', 'Deposito', 'Retiro','Saldo','TipoMovimiento','Contraparte','InstitucionContraparte','ConceptoMovimiento']]
    return df


def _concepto_movimiento(descripciones, tipo):
    descripcion = "-"
    if re.search("SPEI", tipo):
        if descripciones.count("|") > 2:
            descripcion = descripciones.split("|")[2]
            if re.search(r"\d{7}", descripcion):
                descripcion = descripcion.replace(re.search(r"\d{7}", descripcion).group(), "")
    return descripcion

def analisis_concepto(df):
    df["ConceptoMovimiento"] = [_concepto_movimiento(d, t) for d, t in zip(df["Descripcion"], df["TipoMovimiento"])]
    return df

def _institucion_contraparte(descripcion):
    concepto = descripcion.split("|")[1]
    if re.search("SPEI RECIBIDO", concepto):
        return concepto.replace("SPEI RECIBIDO", "")
    elif re.search("SPEI ENVIADO", concepto):
        return concepto.replace("SPEI ENVIADO", "")
    elif re.search("SPEI DEVUELTO", concepto):
        return concepto.replace("SPEI DEVUELTO", "")
    return "Sin Contraparte"

def analisis_institucion_contraparte(df):
    df["InstitucionContraparte"] = [_institucion_contraparte(d) for d in df["Descripcion"]]
    return df

def _contraparte(concepto, tipo):
    if re.search("SPEI", tipo):
        if concepto.count("|") > 2:
            return concepto.split("|")[-1]
        return "SPEI CON ERROR"
    elif re.search("COMPRA", tipo):
        return concepto.split("|")[1]
    elif re.search("PAGO", concepto) and re.search("TERCERO", concepto):
        if re.search(r"\w{4} \d{10}", concepto):
            return re.search(r"\w{4} \d{10}", concepto).group()
    return "-"

def analisis_contraparte(df):
    df["Contraparte"] = [_contraparte(d, t) for d, t in zip(df["Descripcion"], df["TipoMovimiento"])]
    return df

def _tipo_movimiento(descripcion):
    concepto = descripcion.split("|")[1]
    if re.search("SPEI", concepto):
        return "SPEI"
    elif re.search("DEPOSITO", concepto):
        return "DEPOSITO"
    elif re.search("PAGO", concepto):
        return "PAGO"
    elif re.search("RFC", descripcion):
        return "COMPRA"
    elif re.search("COM", descripcion) and not re.search("IVA", concepto):
        return "COMISION"
    elif re.search("IVA", descripcion):
        return "IVACOMISION"
    return "OTRO"

def analisis_tipo_movimiento(df):
    df["TipoMovimiento"] = [_tipo_movimiento(d) for d in df["Descripcion"]]
    return df


class BBVAExtractor:
    # 1️⃣ Constantes de clase
    months: List[str] = [
        'ENE','FEB','MAR','ABR','MAY','JUN',
        'JUL','AGO','SEP','OCT','NOV','DIC'
    ]
    months_pattern: str = '|'.join(months)
    double_date_pattern: str = rf"\b\d{{2}}[/I]?({months_pattern})\b\s+\d{{2}}[/I]?({months_pattern})\b"
    money_regex: str = r'\b\d{1,3}(?:,\d{3})*\.\d{2}\b'

    def __init__(self, text: str, ocr: dict):
        self.text = text
        self.ocr  = ocr
        self.flattened_ocr: pd.DataFrame = pd.DataFrame()

    def _flatten_ocr(self) -> None:
        """Aplana el OCR en un DataFrame ['word','geometry']"""
        words: List[tuple] = []
        for page_index, page in enumerate(self.ocr, 1):
            for item in page['items']:
                for block in item['blocks']:
                    for line in block['lines']:
                        for word in line['words']:
                            words.append((word['value'], word['geometry'], page_index))
        self.flattened_ocr = pd.DataFrame(words, columns=['word','geometry','page'])
        self.flattened_ocr['x0'] = self.flattened_ocr['geometry'].apply(lambda g: g[0])
        self.flattened_ocr['y0'] = self.flattened_ocr['geometry'].apply(lambda g: g[1])
        self.flattened_ocr['x1'] = self.flattened_ocr['geometry'].apply(lambda g: g[2])
        self.flattened_ocr['y1'] = self.flattened_ocr['geometry'].apply(lambda g: g[3])
        self.flattened_ocr.sort_values(by=['page','y0','x0'], inplace=True)
        self.flattened_ocr = self.flattened_ocr[~((self.flattened_ocr['page']==1) & (self.flattened_ocr['y0']<0.65))]
        self.flattened_ocr.reset_index(drop=True, inplace=True)

    def _split_text(self) -> List[str]:
        """Divide el texto en fragmentos que empiezan con un par de fechas"""
        matches = list(re.finditer(self.double_date_pattern, self.text))
        if not matches:
            return [self.text.strip()]

        parts: List[str] = []
        for i, m in enumerate(matches):
            start = m.start()
            end   = matches[i+1].start() if i+1 < len(matches) else len(self.text)
            parts.append(self.text[start:end].strip())
        return parts

    def _build_dataframe(self, parts: List[str]) -> pd.DataFrame:
        """Extrae fecha, montos, saldo y geometrías, y genera el DataFrame final"""
        movimientos: List[Dict[str, Any]] = []

        for fragment in parts:
            # 📅 Fecha
            fecha = re.search(self.double_date_pattern, fragment).group().split()[0]
            # 💰 Montos con dos decimales
            montos = re.findall(self.money_regex, fragment)
            # 📐 Geometrías
            geoms = self.flattened_ocr.loc[
                self.flattened_ocr['word'].str.contains(montos[0], flags=re.IGNORECASE, regex=True)
            ]['geometry'].tolist()
            # limpiamos para no volver a reutilizar
            if len(geoms) != 0:
                geoms = geoms[0]
                index = self.flattened_ocr.index[self.flattened_ocr['word'] == montos[0]][0]
                self.flattened_ocr = self.flattened_ocr.drop(index)

            bbva_index = fragment.find('BBVA MEXICO')
            if bbva_index != -1:
                fragment = fragment[:bbva_index].strip()
                
            # Remove first occurrence of duplicated amount and saldo from the fragment text
            for i in range(len(montos)):
                fragment = re.sub(rf'\b{re.escape(montos[i])}\b', '', fragment, count=1)
            fragment = re.sub(r'\n{2,}', '\n', fragment).strip()  
                          
            movimientos.append({
                "fecha":      fecha,
                "descripcion": re.sub(r'[\s|]+', ' ', re.sub(self.double_date_pattern, '', fragment, count=1)).strip(),
                "monto":      montos[0],
                "saldo":      montos[2] if len(montos)>2 else None,
                "geometry":   geoms
            })

        df = pd.DataFrame(movimientos)
        # 🔄 Postprocesado
        df['monto'] = df['monto'].str.replace(',','').astype(float)
        if df['saldo'].notnull().any():
            df['saldo'] = df['saldo'].str.replace(',','').astype(float)
        df['x0_pos'] = df['geometry'].apply(lambda g: g[0] if g else None)
        df['x1_pos'] = df['geometry'].apply(lambda g: g[2] if g else None)
        df['x_pos']  = (df['x0_pos'] + df['x1_pos'])/2

        # Determinar signo según posición
        df['monto'] = df.apply(
            lambda r: r['monto'] if pd.isnull(r['x_pos'])
                      else ( r['monto'] if r['x_pos']>0.68 else -r['monto'] ),
            axis=1
        )
        df['retiro']      = df['monto'].apply(lambda v: abs(v) if v<0 else 0)
        df['deposito']      = df['monto'].apply(lambda v: v if v>0 else 0)
        df['confidence'] = df['x_pos'].notnull()

        return df[['fecha','descripcion','retiro','deposito','saldo']]

    def extract(self) -> pd.DataFrame:
        """Método interno que corre todo el pipeline"""
        self._flatten_ocr()
        partes = self._split_text()
        return self._build_dataframe(partes)

    @classmethod
    def parse(cls, text: str, ocr: dict) -> pd.DataFrame:
        """
        INTERFAZ PRINCIPAL ► Pasa solo text y ocr, devuelve el DataFrame listo.
        """
        extractor = cls(text, ocr)
        return extractor.extract()