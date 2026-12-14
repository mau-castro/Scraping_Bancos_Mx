import re
from typing import Tuple, Optional

from ._pdf import abrir_pdf
import pandas as pd
from ._normalizacion import montos_cero


# Límites de columnas del PDF de Banjercito (x0, x1) obtenidos de los
# rectángulos del encabezado de la tabla "DETALLE DE MOVIMIENTOS".
COL_BOUNDS = {
    "dia_oper":   (28, 56),
    "dia_regis":  (56, 83),
    "concepto":   (83, 253),
    "usuario":    (253, 304),
    "referencia": (304, 367),
    "cargos":     (367, 441),
    "abonos":     (441, 516),
    "saldo":      (516, 590),
}

HAS_NUMERIC_RE = re.compile(r"^[\d,.]+$")
# Columnas "Oper"/"Regis" de un movimiento real: "M D" (p. ej. "11 3")
FECHA_OPER_RE = re.compile(r"^\d{1,2}\s*\d{1,2}$")
# Texto de pie de página que no es parte de la tabla de movimientos
PIE_PAGINA_RE = re.compile(r"^(?:Nota:|Comprobante sin valor)", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Funciones auxiliares
# ---------------------------------------------------------------------------

def _split_line_cols(line_chars: list) -> dict:
    """Divide una línea en columnas con una sola pasada por los caracteres."""
    values = {key: [] for key in COL_BOUNDS}

    for c in line_chars:
        x0 = c["x0"]
        if x0 < COL_BOUNDS["dia_oper"][0] or x0 >= COL_BOUNDS["saldo"][1]:
            continue

        if x0 < COL_BOUNDS["dia_oper"][1]:
            values["dia_oper"].append(c["text"])
        elif x0 < COL_BOUNDS["dia_regis"][1]:
            values["dia_regis"].append(c["text"])
        elif x0 < COL_BOUNDS["concepto"][1]:
            values["concepto"].append(c["text"])
        elif x0 < COL_BOUNDS["usuario"][1]:
            values["usuario"].append(c["text"])
        elif x0 < COL_BOUNDS["referencia"][1]:
            values["referencia"].append(c["text"])
        elif x0 < COL_BOUNDS["cargos"][1]:
            values["cargos"].append(c["text"])
        elif x0 < COL_BOUNDS["abonos"][1]:
            values["abonos"].append(c["text"])
        else:
            values["saldo"].append(c["text"])

    return {k: "".join(v).strip() for k, v in values.items()}


def _line_text(line_chars: list) -> str:
    return "".join(c["text"] for c in line_chars).strip()


def _group_lines(chars: list, tol: float = 1.5) -> list:
    """Agrupa caracteres por su coordenada 'top' con tolerancia."""
    if not chars:
        return []
    sorted_chars = sorted(chars, key=lambda c: (c["top"], c["x0"]))
    lines: list = []
    current_top = sorted_chars[0]["top"]
    current_chars = [sorted_chars[0]]

    for c in sorted_chars[1:]:
        if abs(c["top"] - current_top) <= tol:
            current_chars.append(c)
        else:
            lines.append((current_top, current_chars))
            current_top = c["top"]
            current_chars = [c]
    lines.append((current_top, current_chars))
    return lines


def _find_data_start_index(lines: list) -> int:
    """Encuentra el índice donde inicia la data de movimientos."""
    header_idx = -1

    for idx, (_top, line_chars) in enumerate(lines):
        text = _line_text(line_chars).upper()
        if "DETALLE DE MOVIMIENTOS" in text:
            header_idx = idx
            continue

        if "CONCEPTO" in text and ("DÍA" in text or "DIA" in text):
            if header_idx == -1 or idx >= header_idx:
                return idx + 1

    return -1


def _parse_monto(val: str) -> Optional[float]:
    """Convierte un string de monto a float, o None si está vacío."""
    if not val or not val.strip():
        return None
    val = val.replace(",", "").strip()
    try:
        return float(val)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Función principal
# ---------------------------------------------------------------------------

MESES = {
    "ENERO": "01", "FEBRERO": "02", "MARZO": "03", "ABRIL": "04",
    "MAYO": "05", "JUNIO": "06", "JULIO": "07", "AGOSTO": "08",
    "SEPTIEMBRE": "09", "OCTUBRE": "10", "NOVIEMBRE": "11", "DICIEMBRE": "12",
}


def _extraer_anio_mes(pdf) -> Tuple[str, str]:
    """Extrae año y mes numérico del texto 'Fecha de Corte' en cualquier página."""
    for page in pdf.pages:
        text = page.extract_text() or ""
        match = re.search(r"Fecha de Corte\.?:?\s*\d{1,2}\s+(\w+)\s+(\d{4})", text)
        if match:
            mes_nombre = match.group(1).upper()
            anio = match.group(2)
            mes = MESES.get(mes_nombre, "01")
            return anio, mes
    return "", ""


@montos_cero
def Scrap_Estado_Banjercito(ruta_archivo: str) -> pd.DataFrame:
    """
    Extrae la tabla de movimientos de un estado de cuenta de Banjercito.

    Parameters
    ----------
    ruta_archivo : str
        Ruta al archivo PDF del estado de cuenta de Banjercito.

    Returns
    -------
    pd.DataFrame
        DataFrame con columnas: fecha, descripcion, retiro, deposito, saldo
    """
    all_movements: list = []

    with abrir_pdf(ruta_archivo) as pdf:
        anio, _mes_corte = _extraer_anio_mes(pdf)
        tabla_iniciada = False

        for page in pdf.pages:
            chars = page.chars
            if not chars:
                continue

            lines = _group_lines(chars)
            data_start = _find_data_start_index(lines)
            if data_start == -1:
                if not tabla_iniciada:
                    # Todavía no llegamos a la tabla de movimientos (portada, resumen, etc.)
                    continue
                # Página de continuación: no repite el encabezado, pero ya
                # sabemos que la tabla empezó, así que procesamos desde el inicio.
                data_start = 0
            else:
                tabla_iniciada = True

            current_movement = None

            for _top, line_chars in lines[data_start:]:
                cols = _split_line_cols(line_chars)
                dia_oper = cols["dia_oper"]
                dia_regis = cols["dia_regis"]
                concepto = cols["concepto"]
                usuario = cols["usuario"]
                referencia = cols["referencia"]
                cargos = cols["cargos"]
                abonos = cols["abonos"]
                saldo = cols["saldo"]

                # Saltar encabezado de columnas
                if "Concepto" in concepto or "Día" in dia_oper:
                    continue

                # Saltar fila de saldo inicial (SALDO...)
                if "SALDO" in abonos:
                    continue

                # Pie de página (notas, leyendas): la tabla de esta página terminó,
                # y su texto no debe pegarse al último movimiento.
                if current_movement and (
                    PIE_PAGINA_RE.match(_line_text(line_chars))
                    or (dia_oper and not FECHA_OPER_RE.match(dia_oper))
                ):
                    break

                # Ignorar texto fuera de la tabla
                has_table_data = bool(dia_oper or saldo or cargos or abonos)
                if not has_table_data and not current_movement:
                    continue

                # Detectar nueva fila de movimiento:
                # 1) Tiene saldo numérico, O
                # 2) Tiene dia_oper + (cargos o abonos) → movimiento en borde de página sin saldo
                has_saldo = bool(saldo and HAS_NUMERIC_RE.match(saldo))
                has_monto = bool(cargos or abonos)
                is_new_movement = has_saldo or (bool(dia_oper) and has_monto and not has_saldo)

                if is_new_movement:
                    if current_movement:
                        all_movements.append(current_movement)

                    current_movement = {
                        "dia_oper": dia_oper,
                        "dia_regis": dia_regis,
                        "concepto": concepto,
                        "usuario": usuario,
                        "referencia": referencia,
                        "cargos": cargos,
                        "abonos": abonos,
                        "saldo": saldo,
                    }
                elif current_movement and (concepto or usuario or referencia):
                    # Línea de continuación: se conserva todo el texto, aunque
                    # solo traiga usuario o referencia
                    for campo, valor in (("concepto", concepto), ("usuario", usuario), ("referencia", referencia)):
                        if valor:
                            current_movement[campo] = (current_movement[campo] + " " + valor).strip()

            if current_movement:
                all_movements.append(current_movement)

    if not all_movements:
        return pd.DataFrame(columns=["fecha", "descripcion", "retiro", "deposito", "saldo"])

    df = pd.DataFrame(all_movements)

    # Construir fecha dd/mm/yyyy a partir de "M D" (el PDF imprime el mes
    # primero: "10 13" = 13 de octubre) y el año de la fecha de corte
    def _format_fecha(row):
        raw = row["dia_regis"].strip() if row["dia_regis"].strip() else row["dia_oper"].strip()
        parts = raw.split()
        if len(parts) == 2:
            mes = parts[0].zfill(2)
            dia = parts[1].zfill(2)
            return f"{dia}/{mes}/{anio}"
        return raw

    df["fecha"] = df.apply(_format_fecha, axis=1)

    # Construir descripción: concepto + usuario + referencia (separados por espacio)
    df["descripcion"] = (
        (df["concepto"] + " " + df["usuario"] + " " + df["referencia"])
        .str.replace(r"[\s|]+", " ", regex=True)
        .str.strip()
    )

    # Parsear montos numéricos
    df["retiro"]   = df["cargos"].apply(_parse_monto)
    df["deposito"] = df["abonos"].apply(_parse_monto)
    df["saldo"]     = df["saldo"].apply(_parse_monto)
    
    # Quita filas donde no haya retiro ni depósito (ej. filas de continuación sin monto)
    df = df[~((df["retiro"].isna() | (df["retiro"] == 0)) & (df["deposito"].isna() | (df["deposito"] == 0)))]

    # Cuando el saldo queda en 0.00 el PDF deja la celda vacía: se reconstruye
    # con el saldo corrido (saldo previo - retiro + depósito).
    saldos = df["saldo"].tolist()
    retiros = df["retiro"].fillna(0.0).tolist()
    depositos = df["deposito"].fillna(0.0).tolist()
    for i, s_i in enumerate(saldos):
        if pd.isna(s_i) and i > 0 and not pd.isna(saldos[i - 1]):
            saldos[i] = round(saldos[i - 1] - retiros[i] + depositos[i], 2)
    df["saldo"] = saldos

    return df[["fecha", "descripcion", "retiro", "deposito", "saldo"]].copy()
