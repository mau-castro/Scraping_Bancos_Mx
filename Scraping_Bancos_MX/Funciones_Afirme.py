import pandas as pd
import re
from ._pdf import abrir_pdf
from ._tabla_chars import numerar_movimientos, unificar_por_movimiento, unificar_por_top

from ._normalizacion import normalizar_columnas_estandar, montos_cero

@montos_cero
def Scrap_Estado_Afirme(ruta_archivo):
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
    # Concepto (todas las lineas del movimiento) + Origen/Referencia (primera fila y continuaciones)
    df["Concepto"] = [
        compactar_descripcion(concepto, origen, origen_extra)
        for concepto, origen, origen_extra in zip(df["Concepto"], df["Origen"], df["OrigenContinuacion"])
    ]
    df = df.drop(['Movimiento', 'OrigenContinuacion'], axis=1)
    # Los montos vienen como "$ 14,150.00"; sin quitar el "$" se leen como NaN (-> 0)
    for col in ("Deposito", "Retiro", "Saldo"):
        df[col] = df[col].astype(str).str.replace(r"[$\s]", "", regex=True)
    return normalizar_columnas_estandar(df)

def _concepto_movimiento(texto):
    if re.search("CONCEPTO:", texto):
        concepto = texto.split("CONCEPTO:")[1]
        concepto = concepto.split("|")[0]
        if "|HORA" in texto:
            concepto = concepto.split("|HORA:")[0]
        return concepto.replace("|", "")
    elif " CON|CEPTO:" in texto:
        return texto.split(" CON|CEPTO:")[1]
    return texto.replace("|", "")

def analisis_concepto(df):
    df["ConceptoMovimiento"] = [_concepto_movimiento(t) for t in df["Concepto"]]
    return df

def _institucion_contraparte(texto):
    if re.search("SPEI", texto):
        return texto.split("|")[1].split("-")[1]
    elif re.search("OTRO BANCO", texto):
        return "OTRO BANCO"
    return "-"

def analisis_institucion_contraparte(df):
    df["InstitucionContraparte"] = [_institucion_contraparte(t) for t in df["Concepto"]]
    return df

def _contraparte(texto):
    if re.search("DESTINATARIO", texto):
        destinatario = texto.split("DESTINATARIO:")[1]
        destinatario = destinatario.split("(DA")[0]
        return destinatario.replace("|", "")
    elif re.search("EMISOR:", texto):
        return texto.split("EMISOR:")[1].split("|")[0]
    cheque = "-"
    banco = ""
    return f"{cheque} {banco}"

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
    return "OTRO"
    #Se busco el saber cuando identificar un pago y compra pero solo se tiene un estado de cuenta afirme por lo que solo se vieron
    #estos casos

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
        if re.search("DíaDescripciónReferenciaDepósitosRetirosSaldo", texto) :
                movimientos = extraer_movimientos_pagina(pagina,texto)
                df = pd.concat([df, pd.DataFrame(movimientos)])    
                contador += 1
    df = corregir_concepto(df)
    df = incluir_movimientos(df)
    df = unificar_tabla(df)

    return df

def corregir_concepto(df):
    df = df.reset_index(drop=True)
    for index,row in df.iterrows():
        # La fila previa debe existir (puede haberse absorbido ya); su Origen tambien se conserva
        if row["Fecha"] != "" and row["Concepto"] == "" and (index-1) in df.index:
            df.loc[index,"Concepto"] = df.loc[index-1,"Concepto"]
            if df.loc[index,"Origen"] == "":
                df.loc[index,"Origen"] = df.loc[index-1,"Origen"]
            df = df.drop(index=index-1) 
    return df
    
def extraer_movimientos_pagina(pagina,texto):
    caracteres = pagina.chars
    columnas = agrupar_columnas(caracteres)
    filas = unificar_columnas(columnas)
    filas = eliminar_movimientos_no_deseados(filas)
    filas = incluir_anio_mes(filas,texto)
    return filas

def incluir_anio_mes(filas,texto):
    anios = {"ENE":1,"FEB":2,"MAR":3,"ABR":4,"MAY":5,"JUN":6,"JUL":7,"AGO":8,"SEP":9,"OCT":10,"NOV":11,"DIC":12}
    periodo = re.search(r"\d{2}[A-Z]{3}\d{4}",texto)
    anio = periodo.group(0)[5:]
    mes =  periodo.group(0)[2:5]
    for index, fila in filas.iterrows():
        if  re.match(r"\d{2}", fila["Fecha"]):
            filas.loc[index,"Fecha"] = fila["Fecha"] + "/" + str(mes) + "/" + str(anio)
    return filas

def agrupar_columnas(caracteres):
    columnas = []
    for caracter in caracteres:
        coordenada = (caracter["x1"])
        # El PDF rellena la descripcion con espacios de ancho fijo que se desbordan sobre
        # Referencia/montos y se intercalan con sus digitos ("6 5 3 5816"); ahi se descartan
        if coordenada > 287 and caracter["text"].isspace():
            continue
        if coordenada <= 60 and coordenada >= 35:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],2),"X":caracter["x1"],"Columna": 0})
        elif coordenada <= 287  and coordenada > 60:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],2),"X":caracter["x1"],"Columna": 1})
        elif coordenada <= 340  and coordenada > 287:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],2),"X":caracter["x1"],"Columna": 2})
        elif coordenada <= 420  and coordenada > 340:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],2),"X":caracter["x1"],"Columna": 3})
        elif coordenada <= 497  and coordenada > 420:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],2),"X":caracter["x1"],"Columna": 4})
        elif coordenada <= 578  and coordenada > 497:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],2),"X":caracter["x1"],"Columna": 5})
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
            concepto = concepto + row["Caracter"]
        elif row["Columna"] == 2:
            origen = origen + row["Caracter"]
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
    for top, (fecha, concepto, origen, deposito, retiro, saldo) in unificar_por_top(columnas, 6):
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
            if row["Fecha"] == "Día" and contador_repeticion == 0:
                filas = filas[filas["Top"] > row["Top"]]
                contador_repeticion += 1
            # El aviso de pie de pagina inicia la linea; asi no se corta un concepto que solo lo menciona
            if  re.match(r"\s*Sus ahorros" ,row["Concepto"]) or re.match(r"\s*Método" ,row["Fecha"]):
                filas = filas[filas["Top"] < row["Top"]]
            #if  row["Fecha"] == "" and row["Concepto"] == "":
            #    filas = filas.drop(index)
    #for index,row in filas.iterrows():
        #if index > 0:
            #if row["Fecha"] == "" and row["Concepto"] == "":
                #filas = filas.drop(index)



    return filas


def incluir_movimientos(df):
    return numerar_movimientos(df, r"\d{2}")

def unificar_movimiento(df):
    df = df.copy()
    concepto = ""
    origen_extra = []
    for index,fila in df.iterrows():
        concepto = concepto + "|" + fila["Concepto"]
        # Origen/Referencia de las filas de continuacion (la primera va en "Origen")
        if index != df.index[0] and fila["Origen"] != "":
            origen_extra.append(fila["Origen"])
    moviemiento = {"Fecha": df.iloc[0,0], "Concepto": concepto, "Origen": df.iloc[0,2], "OrigenContinuacion": " ".join(origen_extra), "Deposito": df.iloc[0,3], "Retiro": df.iloc[0,4], "Saldo": df.iloc[0,5],"Movimiento": df.iloc[0,6]}
    return moviemiento

def unificar_tabla(df):
    return unificar_por_movimiento(df, origen_continuacion=True)
