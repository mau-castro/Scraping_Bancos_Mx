import pandas as pd
import re
from operator import itemgetter

import pymupdf
from pdfplumber.utils.clustering import cluster_objects
from ._normalizacion import montos_cero

MARCADORES_CORTE_TEXTO = ["SALDO TOTAL*", "TOTAL DE MOVIMIENTOS EN EL PERIODO", "RESUMEN DEL PERIODO"]
MARCADORES_FIN_MOVIMIENTOS = [
    "TOTAL DE MOVIMIENTOS EN EL PERIODO",
    "RESUMEN DEL PERIODO",
    "CODIGO",
    "CÓDIGO",
    "SELLO DIGITAL",
    "CADENA ORIGINAL",
    "CERTIFICACION DIGITAL",
    "NOMBRE O RAZON SOCIAL DEL RECEPTOR",
    "NOMBRE O RAZÓN SOCIAL DEL RECEPTOR",
]

RE_FECHA_CORTA = re.compile(r"\d{1,2}\ \w{3}")
RE_REFERENCIA = re.compile(r"\b\d{7,}\b")
RE_ANIO_PERIODO = re.compile(r"PERIODO:.*?(\d{4})")


def _buscar_anio_periodo(texto: str) -> str | None:
    """Busca el año de "PERIODO: ... DE <AAAA>" en el texto de una página."""
    match = RE_ANIO_PERIODO.search(texto)
    return match.group(1) if match else None

@montos_cero
def Scrap_Estado_BanBajio(ruta_archivo):
    with pymupdf.open(ruta_archivo) as estado:
        tabla = analizar_estado(estado)
    tabla = analisis_movimientos(tabla)
    tabla = formatear_tabla(tabla)
    return tabla

RE_MONTO_TEXTO = re.compile(r"\$\s*-?[\d,]+(?:\.\d{2})?-?|-?[\d,]+\.\d{2}-?\s*USD\b")
# Cuentas en dolares: los importes se imprimen como "18,575.00 USD 0.53 USD" (sin "$")
RE_MONTO_USD = re.compile(r"(-?[\d,]+\.\d{2}-?)\s*USD\b")


def _quitar_montos_propios(concepto):
    """Quita solo el monto y el saldo del movimiento (los últimos dos '$' de la
    línea con fecha); los importes citados dentro de la descripción se conservan."""
    segmentos = str(concepto).split("|")
    for i, segmento in enumerate(segmentos):
        montos = list(RE_MONTO_TEXTO.finditer(segmento))
        if not montos:
            continue
        for m in reversed(montos[-2:]):
            segmento = segmento[:m.start()] + " " + segmento[m.end():]
        segmentos[i] = segmento
        break
    return "|".join(segmentos)

def formatear_tabla(df):
    df = df.copy()
    origen = (
        df['Origen']
        .fillna("-")
        .astype(str)
        .replace({"nan": "-", "None": "-"})
        .str.strip()
    )
    concepto = (
        df['Concepto']
        .fillna("-")
        .astype(str)
        .replace({"nan": "-", "None": "-"})
        .map(_quitar_montos_propios)
        .str.replace("|", " ", regex=False)
        .str.replace(r"°\d{4}°", " ", regex=True)  # marcador interno del año
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )
    df['descripcion'] = (origen + " " + concepto).str.replace(r"\s+", " ", regex=True).str.strip()
    df['descripcion'] = df['descripcion'].str.replace(r"^-\s-$", "-", regex=True)
    df['fecha'] = df['Fecha'].apply(lambda x: x.strip().replace(" ", "/") if isinstance(x, str) else x)
    df['deposito'] = pd.to_numeric(df['Deposito'].astype(str).str.replace(',', '', regex=False), errors='coerce')
    df['retiro'] = pd.to_numeric(df['Retiro'].astype(str).str.replace(',', '', regex=False), errors='coerce')
    df['saldo'] = pd.to_numeric(df['Saldo'].astype(str).str.replace(',', '', regex=False), errors='coerce')
    df = df[['fecha', 'descripcion', 'deposito', 'retiro', 'saldo']]
    return df

def _texto_pagina(pagina, x_tolerance=3, y_tolerance=3):
    """Texto de la página, equivalente a ``pdfplumber.Page.extract_text_simple()``.

    Usa los caracteres reales del stream (``get_texttrace``; ``get_text`` mete
    espacios sintéticos que cambian el texto) y reproduce el agrupado por línea
    (tolerancia en ``top``) y el criterio de espacio por hueco en ``x`` de
    pdfplumber, ~25x más rápido que pdfminer.
    """
    if pagina.rotation:
        return _texto_pagina_pdfplumber(pagina)
    caracteres = [
        {"text": chr(unicode), "x0": bbox[0], "x1": bbox[2], "top": bbox[1]}
        for span in pagina.get_texttrace()
        for unicode, _glyph, _origen, bbox in span["chars"]
    ]
    lineas = []
    for grupo in cluster_objects(caracteres, itemgetter("top"), y_tolerance):
        linea = ""
        ultimo_x1 = None
        for c in sorted(grupo, key=itemgetter("x0")):
            if ultimo_x1 is not None and c["x0"] > ultimo_x1 + x_tolerance:
                linea += " "
            ultimo_x1 = c["x1"]
            linea += c["text"]
        lineas.append(linea)
    return "\n".join(lineas)


def _texto_pagina_pdfplumber(pagina):
    """Fallback para páginas rotadas: delega en pdfplumber (más lento)."""
    import pdfplumber

    with pdfplumber.open(pagina.parent.name) as pdf:
        pag = pdf.pages[pagina.number]
        return pag.extract_text_simple() or pag.extract_text() or ""


def extraer_movimientos_primera_pagina(pagina):
    """Compatibilidad: recibe una página de pdfplumber."""
    texto_pagina = pagina.extract_text_simple() or pagina.extract_text() or ""

    return _extraer_movimientos_desde_texto(texto_pagina)

def _extraer_movimientos_desde_texto(texto_pagina, anio_fallback=None):
    if "FECHA DESCRIPCION DE LA OPERACION" not in texto_pagina:
        return False

    # El año normalmente sale de la línea "PERIODO: ... DE <AAAA>" de esta
    # misma página, pero esa línea puede vivir en la carátula (otra página)
    # si el detalle de movimientos empieza en una página aparte; en ese caso
    # se usa el año encontrado previamente en el documento (anio_fallback).
    periodo = _buscar_anio_periodo(texto_pagina) or anio_fallback
    texto = texto_pagina.split("FECHA DESCRIPCION DE LA OPERACION", 1)

    ultima_pagina = False
    if len(texto) == 1:
        return False
    else:
        texto = texto[1]
        texto = texto.split("CONTINUA EN LA SIGUIENTE PAGINA", 1)[0]
        if "TOTAL DE MOVIMIENTOS EN EL PERIODO" in texto:
            ultima_pagina = True
        for marcador in MARCADORES_CORTE_TEXTO:
            texto = texto.split(marcador, 1)[0]
        texto = texto.split("\n")
        texto = texto[2:]
        if ultima_pagina:
            # Antes se quitaban siempre las últimas 3 líneas; ahora solo se
            # descarta el movimiento incompleto del final (desde su línea con
            # fecha) y se conservan las líneas de detalle del movimiento previo.
            cola = texto[-3:]
            fechas_cola = [i for i, linea in enumerate(cola)
                           if re.match(r"\d{1,2} \w{3}", linea) and not RE_MONTO_TEXTO.search(linea)]
            if fechas_cola:
                texto = texto[:len(texto) - 3 + fechas_cola[0]]
            else:
                texto = texto[:-1] if texto and not texto[-1].strip() else texto
        if periodo and periodo.isdigit() and len(periodo) == 4:
            texto.append(f"°{periodo}°")
        return texto

def scrap_movimientos(movimientos):
    numero_movimiento = 0
    movimientos_identificados = []
    # Cada producto (cuenta) abre su tabla con una linea "SALDO INICIAL": ese saldo
    # es la referencia de su primer movimiento. Solo se devuelve la cuenta principal
    # (la primera con movimientos): otro "SALDO INICIAL" despues de sus movimientos
    # abre otra cuenta del mismo estado (p. ej. la de credito PYME) y ahi se corta.
    en_movimiento = False
    saldo_inicial_pendiente = None

    for movimiento in movimientos:
        if not str(movimiento).strip():
            continue

        movimiento_mayus = str(movimiento).upper()
        # Los marcadores solo cuentan al inicio de la línea (no dentro de una descripción)
        if any(movimiento_mayus.lstrip().startswith(marcador) for marcador in MARCADORES_FIN_MOVIMIENTOS):
            break

        if movimiento_mayus.lstrip().startswith("SALDO INICIAL"):
            if en_movimiento:
                break
            monto_inicial = re.search(r"-?[\d,]+\.\d{2}", str(movimiento))
            saldo_inicial_pendiente = monto_inicial.group().replace(",", "") if monto_inicial else None
            continue

        saldo_inicial = None
        if re.match(r"\d{1,2} \w{3}",movimiento):
            numero_movimiento += 1
            en_movimiento = True
            saldo_inicial, saldo_inicial_pendiente = saldo_inicial_pendiente, None

        if numero_movimiento == 0 or not en_movimiento:
            continue

        movimientos_identificados.append({"movimiento":movimiento,"numero_movimiento":numero_movimiento,"saldo_inicial":saldo_inicial})

    return pd.DataFrame(movimientos_identificados)
        
def obtener_montos_movimiento(movimiento):
    montos_usd = RE_MONTO_USD.findall(movimiento)
    if montos_usd:
        # Cuenta en dolares: "<monto> USD <saldo> USD" (solo saldo en el saldo inicial)
        montos_usd = [m.replace(" ", "") for m in montos_usd]
        saldo = montos_usd[-1]
        monto = montos_usd[-2] if len(montos_usd) > 1 else 0
        if str(monto)[-1] == "-":
            monto = monto[:-1]
            saldo = "-" + saldo
        elif saldo.endswith("-"):
            saldo = "-" + saldo[:-1]
        return monto, saldo
    movimiento = movimiento.replace(" ","")
    movimiento = movimiento.split("$")
    if len(movimiento) == 2:
        monto = 0
        saldo = movimiento[-1]
    elif len(movimiento) >2:
        monto = movimiento[-2]
        saldo = movimiento[-1]
    else:
        monto = -1
        saldo = -1
    if str(monto)[-1] == "-":
        monto = monto[:-1]
        saldo = "-" + saldo
    return monto,saldo

def extraer_montos_saldos(movimientos):
    movimientos = movimientos.copy()
    montos_saldos = movimientos["movimiento"].astype(str).map(obtener_montos_movimiento)
    movimientos["Monto"] = montos_saldos.str[0].astype(str)
    movimientos["Saldo"] = montos_saldos.str[1].astype(str)
    return movimientos

def unificar_movimiento(df):
    df = df.copy()
    descripcion = ""
    for index,fila in df.iterrows():
        descripcion = descripcion + "|" + fila["movimiento"]
    moviemiento = {"Descripcion":descripcion,"Movimiento":df.iloc[0,1],"Monto":df.iloc[0,2],"Saldo":df.iloc[0,3]}
    return moviemiento

def unificar_tabla(movimmientos):
    if movimmientos.empty:
        return pd.DataFrame(columns=["Descripcion", "Movimiento", "Monto", "Saldo", "SaldoInicial"])

    tabla = (
        movimmientos.groupby("numero_movimiento", sort=False)
        .agg(
            Descripcion=("movimiento", lambda serie: "|" + "|".join(serie.astype(str))),
            Monto=("Monto", "first"),
            Saldo=("Saldo", "first"),
            SaldoInicial=("saldo_inicial", "first"),
        )
        .reset_index()
        .rename(columns={"numero_movimiento": "Movimiento"})
    )
    return tabla[["Descripcion", "Movimiento", "Monto", "Saldo", "SaldoInicial"]]

def extraer_movimientos_estado_de_cuenta(estado):
    """Movimientos del estado de cuenta (``estado``: pymupdf.Document).

    El texto se extrae página por página y se corta al terminar la tabla de
    movimientos; las páginas posteriores (fiscal, etc.) ya no se procesan.
    """
    movimientos = []
    en_tabla = False
    textos = {}

    def texto(i):
        if i not in textos:
            textos[i] = _texto_pagina(estado[i])
        return textos[i]

    anio_fallback = None
    fallback_calculado = False

    for i in range(len(estado)):
        texto_pagina = texto(i)
        if not fallback_calculado and not _buscar_anio_periodo(texto_pagina):
            # Solo si la página no trae su propio año se busca el primero del
            # documento (mismo criterio que antes, pero sin leer todo por adelantado).
            for j in range(len(estado)):
                anio_fallback = _buscar_anio_periodo(texto(j))
                if anio_fallback:
                    break
            fallback_calculado = True
        movs = _extraer_movimientos_desde_texto(texto_pagina, anio_fallback)
        if movs:
            en_tabla = True
            movimientos.extend(movs)
            continue

        if en_tabla:
            break

    return movimientos
    

def identificar_cargo_abono(df):
    df = df.copy()
    df["Cargos"] = ""
    df["Abonos"] = ""

    saldo = pd.to_numeric(df["Saldo"].astype(str).str.replace(",", "", regex=False), errors="coerce")
    monto = pd.to_numeric(df["Monto"].astype(str).str.replace(",", "", regex=False), errors="coerce")

    saldo_anterior = saldo.shift(1)
    if "SaldoInicial" in df.columns:
        # el primer movimiento de cada producto parte de su propio saldo inicial
        saldo_inicial = pd.to_numeric(df["SaldoInicial"], errors="coerce")
        saldo_anterior = saldo_anterior.where(saldo_inicial.isna(), saldo_inicial)
    saldo_ideal = (saldo_anterior + monto).round(2)

    mask_base = saldo.notna() & saldo_anterior.notna() & monto.notna()
    mask_abono = mask_base & (saldo == saldo_ideal)
    mask_cargo = mask_base & ~mask_abono

    monto_txt = monto.abs().map(lambda x: f"{x:.2f}" if pd.notna(x) else "")
    df.loc[mask_abono, "Abonos"] = monto_txt[mask_abono]
    df.loc[mask_cargo, "Cargos"] = monto_txt[mask_cargo]

    mask_pendiente = (
        (df["Cargos"].astype(str).str.strip() == "")
        & (df["Abonos"].astype(str).str.strip() == "")
        & monto.notna()
    )

    descripcion_mayus = df["Descripcion"].fillna("").astype(str).str.upper()
    mask_claves_abono = descripcion_mayus.str.contains(r"DEPÓSITO|DEPOSITO|ABONO|RECIBIDO|ORDENANTE:", regex=True)
    mask_claves_cargo = descripcion_mayus.str.contains(r"ENVÍO|ENVIO|COMPRA|DISPOSICION|PAGO|COMISION|IVA|BENEFICIARIO:", regex=True)

    mask_fallback_cargo = mask_pendiente & ((monto < 0) | mask_claves_cargo | ~mask_claves_abono)
    mask_fallback_abono = mask_pendiente & ~mask_fallback_cargo

    df.loc[mask_fallback_abono, "Abonos"] = monto_txt[mask_fallback_abono]
    df.loc[mask_fallback_cargo, "Cargos"] = monto_txt[mask_fallback_cargo]

    return df

def separar_fecha(df):
    df = df.copy()
    descripcion = df["Descripcion"].fillna("").astype(str)
    fecha = descripcion.str.extract(r"(\d{1,2}\ \w{3})", expand=False)
    df["Fecha"] = fecha
    df["Descripcion"] = descripcion.str.replace(RE_FECHA_CORTA, "", n=1, regex=True)
    return df

def separar_referencia(df):
    df = df.copy()
    descripcion = df["Descripcion"].fillna("").astype(str)
    referencia = descripcion.str.extract(r"(\b\d{7,}\b)", expand=False)
    df["Referencia"] = referencia.fillna("-")
    df["Descripcion"] = descripcion.str.replace(RE_REFERENCIA, "", n=1, regex=True)
    return df

def incluir_anio(df):
    df["Anio"] = None
    estado_diciembre = False
    anio = None
    for index, row in df.iterrows():
        if re.search("°",row["Descripcion"]):
            anio_sin_modificar = row["Descripcion"].split("°")[1]
            anio = anio_sin_modificar.replace("|","")
            #df.at[index, "Descripcion"] = re.sub(f"\|\|\s\|°\|[0-9\|]+\|°", "", row["Descripcion"], count=1)
    if anio is None:
        raise ValueError(
            "No se pudo determinar el año del periodo (no se encontró "
            "'PERIODO: ... DE <AAAA>' en ninguna página del PDF)."
        )
    for index, row in df.iterrows():
        if row["Fecha"] is not None:

            if re.search("DIC",row["Fecha"]):
                df.at[index, "Fecha"] += f"/{anio}"
                estado_diciembre = True
            else:
                if estado_diciembre:
                    df.at[index, "Fecha"] += f"/{int(anio)+1}"
                else:
                    df.at[index, "Fecha"] += f"/{anio}"
    return df

def eliminar_saldo_inicial(df):
    for index, row in df.iterrows():
        if re.search("SALDO INICIAL",row["Descripcion"]):
            df.drop(index, inplace=True)
    return df

def analizar_estado(estado):
    movimientos = extraer_movimientos_estado_de_cuenta(estado)
    movimientos = scrap_movimientos(movimientos)
    movimientos = extraer_montos_saldos(movimientos)
    movimientos = unificar_tabla(movimientos)
    movimientos = identificar_cargo_abono(movimientos)
    movimientos = separar_fecha(movimientos)
    movimientos = separar_referencia(movimientos)
    movimientos = incluir_anio(movimientos)
    movimientos = eliminar_saldo_inicial(movimientos)
    return movimientos

def normalizar_tabla(df):
    df = df.drop('Movimiento', axis=1)
    df = df.drop('Anio', axis=1)
    df = df.drop('Monto', axis=1)
    df = df.rename(columns={"Descripcion": "Concepto", "Referencia": "Origen", "Cargos": "Retiro", "Abonos": "Deposito"})
    df = df[['Fecha', 'Concepto', 'Origen', 'Deposito', 'Retiro','Saldo','TipoMovimiento','Contraparte','InstitucionContraparte','ConceptoMovimiento']]
    return df

def analisis_movimientos(df):
    df = df.copy()
    df = analisis_tipo_movimiento(df)
    df = analisis_contraparte(df)
    df = analisis_institucion_contraparte(df)
    df = analisis_concepto(df)
    df = normalizar_tabla(df)
    return df

def analisis_concepto(df):
    df["ConceptoMovimiento"] = ""
    for index,row in df.iterrows():
        if re.search("SPEI:",row["Descripcion"]):
            concepto = row["Descripcion"].split("SPEI:")[1]
            concepto = concepto.split("$")[0]
        else:
            concepto = "-"
        df.loc[index,"ConceptoMovimiento"] = concepto

    return df


def analisis_institucion_contraparte(df):
    df["InstitucionContraparte"] = ""
    
    for index,row in df.iterrows():
        if re.search("ENVÍO SPEI",row["Descripcion"]):
            texto = row["Descripcion"].split("RECEPTORA:")[1]
            texto = texto.split("|")[0]
        elif re.search("DEPÓSITO SPEI:",row["Descripcion"]):
            texto = row["Descripcion"].split("EMISORA:")[1]
            texto = texto.split("|")[0]
        else:
            texto= "Sin contraparte"
        df.loc[index,"InstitucionContraparte"] = texto

    return df


def analisis_contraparte(df):
    df["Contraparte"] = ""
    for index,row in df.iterrows():
        if re.search("BENEFICIARIO:",row["Descripcion"]):
            beneficiario = row["Descripcion"].split("BENEFICIARIO:")[1]
            beneficiario = beneficiario.split("|")[0]
            df.loc[index,"Contraparte"] = beneficiario
        elif re.search("ORDENANTE:",row["Descripcion"]):
            beneficiario = row["Descripcion"].split("ORDENANTE:")[1]
            beneficiario = beneficiario.split("|")[0]
            df.loc[index,"Contraparte"] = beneficiario
        elif re.search("COMPRA-DISPOSICION",row["Descripcion"]):
            separador = re.search(r"\d{2}\w{3}\d{4}",row["Descripcion"])
            beneficiario = row["Descripcion"].split(separador.group())[1]
            beneficiario = beneficiario.split("$")[0]
            df.loc[index,"Contraparte"] = beneficiario
        else:
            df.loc[index,"Contraparte"] = "-"
    return df

def analisis_tipo_movimiento(df):
    df["TipoMovimiento"] = ""
    for index,row in df.iterrows():
        conceptos = row["Descripcion"].split("|")
        concepto = conceptos[1]
        if re.search("SPEI",concepto) and not re.search("COMISION",concepto) and not re.search("IVA",concepto):
            df.loc[index,"TipoMovimiento"] = "SPEI"
        elif re.search("COMISION",concepto) and not re.search("IVA",concepto):
            df.loc[index,"TipoMovimiento"] = "COMISION"
        elif re.search("IVA",concepto):
            df.loc[index,"TipoMovimiento"] = "IVACOMISION"
        elif re.search("COMPRA-DISPOSICION",concepto):
            df.loc[index,"TipoMovimiento"] = "COMPRA"
        elif re.search("PAGO",concepto):
            df.loc[index,"TipoMovimiento"] = "PAGO"
        else:
            df.loc[index,"TipoMovimiento"] = "OTRO"
    return df
