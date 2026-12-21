import pandas as pd
import re
from ._pdf import abrir_pdf
from ._tabla_chars import numerar_movimientos, unificar_por_movimiento, unificar_por_top

from ._normalizacion import normalizar_columnas_estandar, montos_cero

@montos_cero
def Scrap_Estado_HeyBanco(ruta_archivo):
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
    df = df.drop('Movimiento', axis=1)
    # Las lineas del movimiento se unen con '|' internamente; en la salida solo espacios
    df["Concepto"] = [compactar_descripcion(concepto) for concepto in df["Concepto"]]
    return normalizar_columnas_estandar(df)

def _es_spei_int(texto):
    return bool(re.search("INT SPEI", texto)) or (
        bool(re.search("INT", texto)) and bool(re.search("SPEI", texto))
    )


def _campo_spei(texto, indice, defecto):
    # Campo de un SPEI separado por comas. Las devoluciones ("INT SPEI-Devolucion ...",
    # "INT SPEI-Abono por devolucion ...") no traen banco ni contraparte: se usa el defecto.
    campos = texto.split(",")
    return campos[indice] if len(campos) > indice else defecto


def _concepto_movimiento(texto):
    concepto = texto.split(",")[-1] if _es_spei_int(texto) else "-"
    return concepto.replace("|", "")


def analisis_concepto(df):
    df["ConceptoMovimiento"] = [_concepto_movimiento(t) for t in df["Concepto"]]
    return df


def _institucion_contraparte(texto):
    banco = _campo_spei(texto, 1, "Sin Contraparte") if _es_spei_int(texto) else "Sin Contraparte"
    return banco.replace("|", "")


def analisis_institucion_contraparte(df):
    df["InstitucionContraparte"] = [_institucion_contraparte(t) for t in df["Concepto"]]
    return df


def _contraparte(texto):
    concepto = "-"
    if re.search("TRA", texto) and re.search("474174510", texto) and not re.search("IVA", texto) and not re.search("SPEI", texto):
        separador = re.search(r"\d{2}/\d{2}/\d{4}.", texto)
        concepto = texto.split(separador.group())[1]
    elif _es_spei_int(texto):
        concepto = _campo_spei(texto, 3, "-")
    return concepto.replace("|", "")


def analisis_contraparte(df):
    df["Contraparte"] = [_contraparte(t) for t in df["Concepto"]]
    return df


def _tipo_movimiento(texto):
    concepto = texto.split("|")[1]
    if re.search("SPEI", concepto) and not re.search("IVA", concepto) and not re.search("COM.", concepto):
        return "SPEI"
    elif re.search("TRA", concepto) and re.search("PAGO", concepto, re.IGNORECASE) and not re.search("COM.", concepto):
        return "PAGO"
    elif re.search("omision", concepto) and not re.search("IVA", concepto):
        return "COMISION"
    elif re.search("IVA", concepto):
        return "IVACOMISION"
    elif re.search("RFC", concepto) or re.search("474174510", concepto):
        return "COMPRA"
    return "OTRO"


def analisis_tipo_movimiento(df):
    df["TipoMovimiento"] = [_tipo_movimiento(t) for t in df["Concepto"]]
    return df

def es_encabezado_cuenta(texto):
    # Cada cuenta del "Estado de cuenta unico" abre con su recuadro CUENTA / GAT NOMINAL / TASA
    # (texto ya sin espacios ni saltos de linea)
    return "GATNOMINAL" in texto


def analizar_estados(estado):
    df = pd.DataFrame()
    cuentas = 0
    for pagina in estado.pages:
        texto = pagina.extract_text()
        texto = texto.replace("\n", "")
        texto = texto.replace(" ", "")
        if es_encabezado_cuenta(texto):
            cuentas += 1
            if cuentas > 1:
                # El estado puede traer otras subcuentas (otra cuenta de cheques, la cuenta
                # operativa del credito revolvente, RegioCredito...). Solo se toma la primera,
                # la cuenta principal; las demas vienen despues y se descartan.
                break
        if re.search("DIACONCEPTOCARGOSABONOSSALDO", texto) and not re.search("AbreviaturasCheques", texto) and not re.search("REGIOCUENTA", texto):
                movimientos = extraer_movimientos_pagina(pagina,texto)
                df = pd.concat([df, pd.DataFrame(movimientos)])
    df = df.reset_index(drop=True)
    df = unificar_variaciones_altura(df)
    df = incluir_movimientos(df)
    df = unificar_tabla(df)
    return df



    

def unificar_variaciones_altura(df):
    for index, row in df.iterrows():
        if row["Fecha"] != "" and row["Concepto"] == "":
            df.loc[index+1, "Fecha"] = df.loc[index, "Fecha"]
            df.loc[index+1, "Deposito"] = df.loc[index, "Deposito"]
            df.loc[index+1, "Retiro"] = df.loc[index, "Retiro"]
            df.loc[index+1, "Saldo"] = df.loc[index, "Saldo"]
            df.drop(index, inplace=True)

    return df

def unificar_movimiento(df):
    df = df.copy()
    concepto = ""
    for index,fila in df.iterrows():
        concepto = concepto + "|" + fila["Concepto"]
    moviemiento = {"Fecha": df.iloc[0,0], "Concepto": concepto, "Origen": df.iloc[0,2], "Deposito": df.iloc[0,3], "Retiro": df.iloc[0,4], "Saldo": df.iloc[0,5],"Movimiento": df.iloc[0,6]}
    return moviemiento

def unificar_tabla(df):
    return unificar_por_movimiento(df)

def incluir_movimientos(df):
    return numerar_movimientos(df, r"\d{2}")


def extraer_movimientos_pagina(pagina,texto):
    caracteres = pagina.chars
    columnas = agrupar_columnas(caracteres)
    filas = unificar_columnas(columnas)
    filas = eliminar_movimientos_no_deseados(filas)
    incluir_anio_mes(filas,texto)
    return filas

def incluir_anio_mes(filas,texto):
    anios = {"ENERO":"ENE","FEBRERO":"FEB","MARZO":"MAR","ABRIL":"ABR","MAYO":"MAY","JUNIO":"JUN","JULIO":"JUL","AGOSTO":"AGO","SEPTIEMBRE":"SEP","OCTUBRE":"OCT","NOVIEMBRE":"NOV","DICIEMBRE":"DIC"}
    periodo = re.search(r"del\d{2}al\d{2}de\w+\d{4}",texto)
    periodo = periodo.group(0).replace("del","")
    periodo = periodo.split("de")[1]
    anio = periodo[-4:]
    mes = periodo[:-4]
    mes = anios[mes.upper()]
    filas["Fecha"] = [
        fecha + "/" + mes + "/" + str(anio) if re.match(r"\d{2}", fecha) else fecha
        for fecha in filas["Fecha"]
    ]




def agrupar_columnas(caracteres):
    columnas = []
    for caracter in caracteres:
        coordenada = (caracter["x1"])
        if coordenada <= 50 and coordenada >= 34:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],4),"X":caracter["x1"],"Columna": 0})
        elif coordenada <= 341  and coordenada > 50:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],4),"X":caracter["x1"],"Columna": 1})
        elif coordenada <= 420  and coordenada > 341:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],4),"X":caracter["x1"],"Columna": 2})
        elif coordenada <= 500  and coordenada > 420:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],4),"X":caracter["x1"],"Columna": 3})
        elif coordenada <= 577  and coordenada > 500:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],4),"X":caracter["x1"],"Columna": 4})
    columnas = pd.DataFrame(columnas)
    return columnas

def unificar_columna(top):
    top = top.sort_values(by=["X"])
    fecha = ""
    concepto = ""
    deposito = ""
    retiro = ""
    saldo = ""
    for index, row in top.iterrows():
        if row["Columna"] == 0:
            fecha = fecha + row["Caracter"]
        elif row["Columna"] == 1:
            concepto = concepto + row["Caracter"]
        # El estado imprime CARGOS (x1 <= 420) antes que ABONOS: cargo = retiro, abono = depósito
        elif row["Columna"] == 2:
            retiro = retiro + row["Caracter"]
        elif row["Columna"] == 3:
            deposito = deposito + row["Caracter"]
        elif row["Columna"] == 4:
            saldo = saldo + row["Caracter"]
    fila = {"Fecha": fecha, "Concepto": concepto, "Origen": "", "Deposito": deposito, "Retiro": retiro, "Saldo": saldo, "Top": top["Top"].max()}
    return fila

def unificar_columnas(columnas):
    filas = []
    for top, (fecha, concepto, retiro, deposito, saldo) in unificar_por_top(columnas, 5):
        # El estado imprime CARGOS (columna 2) antes que ABONOS (columna 3)
        filas.append({"Fecha": fecha, "Concepto": concepto, "Origen": "", "Deposito": deposito, "Retiro": retiro, "Saldo": saldo, "Top": top})
    filas = pd.DataFrame(filas)
    
    filas = filas.sort_values(by=["Top"])
    return filas

def eliminar_movimientos_no_deseados(filas):
    filas = filas.reset_index(drop=True)
    for index,row in filas.iterrows():
        if index > 0:
            if row["Fecha"] == "DIA":
                filas = filas[filas["Top"] > row["Top"]]
            elif  re.match(r"\s*Page" ,row["Saldo"]):
                filas = filas[filas["Top"] < row["Top"]]
            elif re.match(r"\s*Total\b",row["Concepto"]):
                # Solo la fila de totales (la linea inicia con "Total"), no un concepto que lo mencione
                filas = filas[filas["Top"] < row["Top"]]



    return filas