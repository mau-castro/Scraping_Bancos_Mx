"""Utilidades compartidas por las pruebas.

- ``reconcilia``: la validación que se usa para todos los bancos,
  ``saldo[i] == saldo[i-1] + deposito[i] - retiro[i]``.
- ``muestra_real``: ruta de un PDF real a partir de una variable de entorno;
  la prueba se omite si no está definida (los EDC reales traen datos
  personales y no se versionan).
"""

import os

import pytest


def reconcilia(df, tolerancia=0.005):
    """Devuelve las filas (a partir de la segunda) cuyo saldo no cuadra."""
    esperado = df["saldo"].shift(1) + df["deposito"] - df["retiro"]
    return df[(df["saldo"] - esperado).abs() > tolerancia].iloc[1:] if len(df) else df


@pytest.fixture
def muestra_real():
    def _ruta(variable):
        ruta = os.environ.get(variable)
        if not ruta or not os.path.isfile(ruta):
            pytest.skip(f"define {variable} con la ruta de un EDC real para correr esta prueba")
        return ruta

    return _ruta
