# Scraping Bancos MX

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.9%2B-blue?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/pypi-v0.1.0-brightgreen?style=for-the-badge&logo=pypi&logoColor=white" alt="PyPI version">
  <img src="https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge" alt="License: MIT">
  <img src="https://img.shields.io/badge/Made%20with-❤️-red?style=for-the-badge" alt="Made with love">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/pdfplumber-✓-orange?style=flat-square" alt="pdfplumber">
  <img src="https://img.shields.io/badge/pandas-✓-purple?style=flat-square" alt="pandas">
  <img src="https://img.shields.io/badge/numpy-✓-lightblue?style=flat-square" alt="numpy">
</p>

---

<p align="center">
  <b>A Python library to extract transaction data from PDF bank statements of major Mexican banks</b>
</p>

---

## Features

- Extract transactions from PDF bank statements
- Supports 20 Mexican banks
- Returns standardized pandas DataFrames
- Easy-to-use API with consistent interface per bank

## Installation

### From git URL (only supported for now until published on PyPI)

```bash
pip install git+https://github.com/abelsr-kosmos/Scraping_Bancos_Mx.git
```

### From Source

```bash
git clone https://github.com/abelsr-kosmos/Scraping_Bancos_Mx.git
cd Scraping_Bancos_Mx
pip install -e .
```

## Quick Start

```python
from Scraping_Bancos_MX import Scrap_Estado_BBVA

# Extract data from a bank statement PDF
df = Scrap_Estado_BBVA("path/to/statement.pdf")

# View the extracted transactions
print(df.head())
```

## Supported Banks

| Bank | Function Name |
|------|---------------|
| Afirme | `Scrap_Estado_Afirme` |
| Azteca | `Scrap_Estado_Azteca` |
| BanBajio | `Scrap_Estado_BanBajio` |
| Banamex | `Scrap_Estado_Banamex` |
| BanCoppel | `BancoppelMovimientosExtractor` (class) |
| Banjercito | `Scrap_Estado_Banjercito` |
| Banorte | `Scrap_Estado_Banorte` |
| BanRegio | `Scrap_Estado_BanRegio` (créditos opcionales: `Scrap_Creditos_BanRegio`, ver `docs/banregio_creditos.md`) |
| Base (Banco BASE) | `Scrap_Estado_Base` |
| BBVA | `Scrap_Estado_BBVA` |
| HeyBanco | `Scrap_Estado_HeyBanco` |
| HSBC | `ParserHSBC` (class) |
| Inbursa | `Scrap_Estado_Inbursa` |
| Intercam | `Scrap_Estado_Intercam` |
| MercadoPago | `EstadoCuentaMovimientosExtractor` (class) |
| Monex | `Scrap_Estado_Monex` |
| Multiva | `Scrap_Estado_Multiva` |
| Nu | `NuTableExtractor` (class) |
| Santander | `Scrap_Estado_Santander` |
| Scotiabank | `Scrap_Estado_Scotiabank` |

> **Nota:** Monex e Intercam pueden tener limitaciones en cuentas con
> múltiples divisas o múltiples cuentas ligadas en un mismo PDF — ver el
> docstring de `Scrap_Estado_Monex`/`Scrap_Estado_Intercam` para el detalle.

## Usage Examples

### Simple Function Interface (Most Banks)

```python
from Scraping_Bancos_MX import Scrap_Estado_BBVA, Scrap_Estado_Banorte

# BBVA
df_bbva = Scrap_Estado_BBVA("bbva_statement.pdf")

# Banorte
df_banorte = Scrap_Estado_Banorte("banorte_statement.pdf")
```

### Class-Based Interface (Some Banks)

```python
from Scraping_Bancos_MX import (
    BancoppelMovimientosExtractor,
    EstadoCuentaMovimientosExtractor,
    NuTableExtractor,
    ParserHSBC
)

# Bancoppel
extractor = BancoppelMovimientosExtractor()
df_bancoppel = extractor.run("bancoppel_statement.pdf")

# MercadoPago
extractor = EstadoCuentaMovimientosExtractor()
df_mp = extractor.run("mercadopago_statement.pdf")

# Nu
extractor = NuTableExtractor()
df_nu = extractor.to_dataframe("nu_statement.pdf")

# HSBC (read the text first, then parse it)
from Scraping_Bancos_MX import Texto_Estado_HSBC
text = Texto_Estado_HSBC("hsbc_statement.pdf")
df_hsbc = ParserHSBC(text).to_dataframe()
```

### Reading the PDF text

HSBC statements store their text in Type3 fonts whose character codes are
EBCDIC (`cp037`) and carry no Unicode map, so `pdfplumber` (or any reader)
returns unreadable text for them. `Texto_Estado_HSBC` decodes it:

```python
from Scraping_Bancos_MX import Texto_Estado_HSBC, leer_texto_pdf

texto = Texto_Estado_HSBC("hsbc_statement.pdf")                     # one string
paginas = Texto_Estado_HSBC("hsbc_statement.pdf", por_pagina=True)  # list, one item per page

# Generic version, for any PDF that uses the same kind of encoding
texto = leer_texto_pdf("statement.pdf", codificacion_type3="cp037")
```

## Unified Interface (optional)

Every bank is also reachable through a common `BankStatementParser` interface
and typed models, without changing what the underlying function/class does:

```python
from Scraping_Bancos_MX import get_parser

parser = get_parser("BBVA")          # any key from PARSERS
df = parser.parse("statement.pdf")   # same DataFrame as Scrap_Estado_BBVA

estado = parser.to_estado_cuenta("statement.pdf")  # typed Movimiento/EstadoCuenta model
print(estado.total_depositos, estado.total_retiros)
```

`PARSERS` lists every supported key (`"BBVA"`, `"Banjercito"`, `"HSBC"`, `"Nu"`,
etc.). This is purely an additive convenience layer — the original
`Scrap_Estado_<Banco>` functions and classes keep working exactly as before.

## Output DataFrame Structure

All functions return a pandas DataFrame with the following columns:

| Column | Description |
|--------|-------------|
| `fecha` | Transaction date (DD/MM/YYYY) |
| `descripcion` | Full transaction description |
| `deposito` | Deposit amount (if applicable) |
| `retiro` | Withdrawal amount (if applicable) |
| `saldo` | Account balance after transaction |

Additional columns may be present depending on the bank:
- `concepto` - Transaction concept/type
- `origen` - Reference/origin of the transaction
- `contraparte` - Counterparty (sender/recipient)
- `institucion_contraparte` - Counterparty's bank institution
- `tipo_movimiento` - Transaction type (SPEI, PAGO, COMPRA, COMISION, etc.)

## Requirements

- Python >= 3.9
- pdfplumber >= 0.10.0
- pandas >= 1.5.0
- numpy >= 1.21.0

## Important Notes

- The PDF file must be **digitized/text-based**, not scanned images
- The statement must be from one of the supported Mexican banks
- The library was tested with bank statements up to February 2026. Newer or significantly older formats may not work correctly
- Some banks may not provide complete details as the extraction relies on text descriptions in the PDF
- Afirme and Inbursa were tested with limited sample data (only one statement each)

## License

MIT License - see LICENSE file for details.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## Support

If you encounter any issues or have questions, please [open an issue](https://github.com/abelsr-kosmos/Scraping_Bancos_Mx/issues) on GitHub.
