"""
Pasos comunes de los extractores que arman la tabla de movimientos a partir
de los caracteres de la página (Afirme, HeyBanco, Inbursa, Santander).

Antes cada paso filtraba el DataFrame completo por cada línea (``top``) o por
cada movimiento y lo recorría con ``iterrows``, lo que era O(líneas x
caracteres) y dominaba el tiempo total. Estas versiones hacen una sola
pasada y dan exactamente el mismo resultado.
"""

from __future__ import annotations

import re
from typing import Iterator, List, Tuple

import numpy as np
import pandas as pd


def unificar_por_top(columnas: pd.DataFrame, n_columnas: int) -> Iterator[Tuple[float, List[str]]]:
    """Agrupa los caracteres por ``Top`` (en orden de aparición) y concatena el
    texto de cada columna (0..n_columnas-1) ordenado por ``X``.

    Equivale a, por cada top de ``columnas["Top"].unique()``::

        grupo = columnas[columnas["Top"] == top].sort_values(by=["X"])
        for _, row in grupo.iterrows(): partes[row["Columna"]] += row["Caracter"]

    El orden por X usa el mismo algoritmo que ``sort_values`` (quicksort de
    NumPy), así que los empates en X se resuelven igual.
    """
    tops = columnas["Top"].tolist()
    xs = columnas["X"].to_numpy()
    caracteres = columnas["Caracter"].tolist()
    cols = columnas["Columna"].tolist()
    grupos = {}
    for i, top in enumerate(tops):
        grupos.setdefault(top, []).append(i)
    for top, indices in grupos.items():
        indices = np.asarray(indices)
        partes: List[List[str]] = [[] for _ in range(n_columnas)]
        for i in indices[np.argsort(xs[indices], kind="quicksort")]:
            c = cols[i]
            if 0 <= c < n_columnas:
                partes[c].append(caracteres[i])
        yield top, ["".join(p) for p in partes]


def numerar_movimientos(df: pd.DataFrame, patron: str) -> pd.DataFrame:
    """``reset_index`` + columna ``Movimiento``: contador que sube en cada fila
    cuya Fecha hace ``re.match(patron)`` (inicio de un movimiento)."""
    df = df.reset_index(drop=True)
    regex = re.compile(patron)
    inicia = [1 if regex.match(fecha) else 0 for fecha in df["Fecha"]]
    df["Movimiento"] = np.cumsum(inicia, dtype=np.int64) if inicia else 0
    return df


def unificar_por_movimiento(df: pd.DataFrame, origen_continuacion: bool = False) -> pd.DataFrame:
    """Una fila por valor de ``Movimiento`` (en orden de aparición).

    Equivale a aplicar el ``unificar_movimiento`` original a cada grupo:
    ``Concepto`` = "|" + concepto de cada fila del grupo; el resto se toma por
    posición de la primera fila (``df.iloc[0, i]``, ojo: la posición 6 es
    ``Top``, que el original guarda bajo la clave "Movimiento"). Con
    ``origen_continuacion`` agrega ``OrigenContinuacion``: los ``Origen`` no
    vacíos de las filas siguientes a la primera, unidos con espacio.
    """
    i_mov = df.columns.get_loc("Movimiento")
    i_concepto = df.columns.get_loc("Concepto")
    i_origen = df.columns.get_loc("Origen") if origen_continuacion else None
    grupos = {}
    for fila in df.itertuples(index=False, name=None):
        grupo = grupos.get(fila[i_mov])
        if grupo is None:
            grupos[fila[i_mov]] = [fila, ["|", fila[i_concepto]], []]
            continue
        grupo[1].append("|")
        grupo[1].append(fila[i_concepto])
        if origen_continuacion and fila[i_origen] != "":
            grupo[2].append(fila[i_origen])

    movimientos = []
    for f, concepto, origen_extra in grupos.values():
        mov = {"Fecha": f[0], "Concepto": "".join(concepto), "Origen": f[2]}
        if origen_continuacion:
            mov["OrigenContinuacion"] = " ".join(origen_extra)
        mov.update({"Deposito": f[3], "Retiro": f[4], "Saldo": f[5], "Movimiento": f[6]})
        movimientos.append(mov)
    return pd.DataFrame(movimientos)
