"""
Lectura de PDFs con PyMuPDF expuesta con la API de pdfplumber que usan los
extractores.

pdfplumber pasa ~90% del tiempo parseando el PDF con pdfminer; el armado de
texto/palabras a partir de los caracteres es barato. Aquí los caracteres se
leen con PyMuPDF (``Page.get_texttrace``, ~10x más rápido) reproduciendo la
geometría de pdfminer (caja vertical = tamaño de fuente desde el ``Descent``
del FontDescriptor, métricas AFM para las 14 fuentes estándar, FontBBox para
Type3) y el texto/palabras se arman con las mismas utilidades de
``pdfplumber.utils``. Así ``extract_text``/``extract_words``/``chars`` dan el
mismo resultado que pdfplumber sin tener que reescribir cada extractor.

Uso (reemplazo directo de ``pdfplumber.open``)::

    from ._pdf import abrir_pdf
    with abrir_pdf(ruta) as pdf:
        for pagina in pdf.pages:
            texto = pagina.extract_text()

Las páginas rotadas o con CropBox distinto de MediaBox (casos donde el
sistema de coordenadas de PyMuPDF y pdfplumber difiere) se delegan a
pdfplumber de forma transparente.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Union

import numpy as np
import pymupdf
from pdfplumber import utils as _plumber_utils

try:  # métricas AFM de las 14 fuentes estándar, las mismas que usa pdfminer
    from pdfminer.fontmetrics import FONT_METRICS as _FONT_METRICS
except ImportError:  # pragma: no cover
    _FONT_METRICS = {}

__all__ = ["abrir_pdf", "leer_texto_pdf", "DocumentoPDF", "PaginaPDF"]

_DECIMALES = 3
_REF = re.compile(r"\s*(\d+)\s+\d+\s+R")
_NUM = r"-?\d*\.?\d+(?:[eE][-+]?\d+)?"


def _ref(valor: str) -> Optional[int]:
    m = _REF.match(valor or "")
    return int(m.group(1)) if m else None


def _numeros(valor: str) -> List[float]:
    return [float(x) for x in re.findall(_NUM, valor or "")]


def _nombre_sin_subset(nombre: str) -> str:
    # "ABCDEF+Arial-BoldMT" -> "Arial-BoldMT"
    return nombre.split("+", 1)[1] if re.match(r"^[A-Z]{6}\+", nombre or "") else (nombre or "")


class _MetricasFuentes:
    """Descent relativo (por unidad de tamaño de fuente) tal como lo calcula pdfminer."""

    def __init__(self, doc: pymupdf.Document):
        self._doc = doc
        self._por_xref: Dict[int, float] = {}

    def _clave(self, xref: int, clave: str):
        try:
            return self._doc.xref_get_key(xref, clave)
        except Exception:
            return ("null", "null")

    def _descent_xref(self, xref: int, subtipo: str, basefont: str) -> Optional[float]:
        if xref in self._por_xref:
            return self._por_xref[xref]

        if subtipo == "Type3":
            bbox = _numeros(self._clave(xref, "FontBBox")[1])
            matriz = _numeros(self._clave(xref, "FontMatrix")[1]) or [0.001, 0, 0, 0.001, 0, 0]
            # pdfminer: descent = FontBBox[1]; vscale = apply_matrix_norm(FontMatrix, (1, 1))[1]
            vscale = matriz[1] + matriz[3] if len(matriz) >= 4 else 0.001
            res = (bbox[1] if len(bbox) == 4 else 0.0) * vscale
            self._por_xref[xref] = res
            return res

        fuente = xref
        tipo, valor = self._clave(xref, "DescendantFonts")
        if tipo == "xref":
            valor = self._doc.xref_object(_ref(valor) or 0, compressed=True)
            tipo = "array"
        if tipo == "array":
            hija = _ref(valor.strip("[] "))
            if hija:
                fuente = hija

        tipo, valor = self._clave(fuente, "FontDescriptor")
        descent: Optional[float] = None
        if tipo == "xref":
            t, v = self._clave(_ref(valor) or 0, "Descent")
            descent = _numeros(v)[0] if t not in ("null",) and _numeros(v) else 0.0
        elif tipo == "dict":
            m = re.search(r"/Descent\s+(" + _NUM + ")", valor)
            descent = float(m.group(1)) if m else 0.0
        else:
            # Sin FontDescriptor: pdfminer usa las métricas AFM de las 14 estándar.
            metricas = _FONT_METRICS.get(_nombre_sin_subset(basefont))
            descent = float(metricas[0].get("Descent", 0)) if metricas else 0.0

        if descent > 0:  # pdfminer fuerza descent negativo
            descent = -descent
        res = descent / 1000.0
        self._por_xref[xref] = res
        return res

    def por_nombre(self, pagina: pymupdf.Page) -> Dict[str, float]:
        """nombre de fuente (como lo reporta get_texttrace) -> descent relativo."""
        res: Dict[str, float] = {}
        for f in pagina.get_fonts(full=True):
            xref, subtipo, basefont = f[0], f[2], f[3]
            if not xref:
                continue
            d = self._descent_xref(xref, subtipo, basefont)
            if d is None:
                continue
            res.setdefault(_nombre_sin_subset(basefont), d)
        return res

    def _cid_es_gid(self, xref: int, subtipo: str, codificacion: str) -> bool:
        """True si en esta fuente CID == GID (Type0 Identity-H/V sobre TrueType
        con CIDToGIDMap identidad, o CFF con Ordering Identity): ahí el
        "(cid:N)" de pdfminer coincide con el GID que reporta MuPDF."""
        if subtipo != "Type0" or codificacion not in ("Identity-H", "Identity-V"):
            return False
        tipo, valor = self._clave(xref, "DescendantFonts")
        if tipo == "xref":
            valor = self._doc.xref_object(_ref(valor) or 0, compressed=True)
        hija = _ref((valor or "").strip("[] "))
        if not hija:
            return False
        subtipo_hija = self._clave(hija, "Subtype")[1]
        if subtipo_hija == "/CIDFontType2":
            tipo, valor = self._clave(hija, "CIDToGIDMap")
            return tipo == "null" or valor == "/Identity"
        if subtipo_hija == "/CIDFontType0":
            # CFF CID-keyed con Ordering Identity: el charset es la identidad.
            info = self._clave(hija, "CIDSystemInfo")
            texto = info[1]
            if info[0] == "xref":
                texto = self._doc.xref_object(_ref(texto) or 0, compressed=True)
            return "/Ordering(Identity)" in texto.replace(" ", "")
        return False

    def fuentes_type3_sin_unicode(self, pagina: pymupdf.Page) -> set:
        """Nombres de fuentes Type3 sin ``ToUnicode`` (su texto solo es legible
        si se conoce la codificación de los códigos de carácter)."""
        return {
            _nombre_sin_subset(f[3])
            for f in pagina.get_fonts(full=True)
            if f[0] and f[2] == "Type3" and self._clave(f[0], "ToUnicode")[0] == "null"
        }

    def fuentes_cid_seguras(self, pagina: pymupdf.Page) -> set:
        """Nombres de fuente cuyos glifos sin Unicode pdfminer reporta igual que MuPDF."""
        seguras, inseguras = set(), set()
        for f in pagina.get_fonts(full=True):
            xref, subtipo, basefont, codificacion = f[0], f[2], f[3], f[5]
            nombre = _nombre_sin_subset(basefont)
            (seguras if xref and self._cid_es_gid(xref, subtipo, codificacion) else inseguras).add(nombre)
        return seguras - inseguras


def _fuente_en(nombre: str, nombres: set) -> bool:
    nombre = _nombre_sin_subset(nombre)
    if nombre in nombres:
        return True
    return any(k.startswith(nombre) or nombre.startswith(k) for k in nombres)


def _buscar_descent(nombre: str, tabla: Dict[str, float]) -> Optional[float]:
    nombre = _nombre_sin_subset(nombre)
    if nombre in tabla:
        return tabla[nombre]
    # MuPDF toma el nombre del programa de fuente embebido, que puede no traer
    # sufijos del BaseFont (p. ej. "-ANSI").
    candidatos = [v for k, v in tabla.items() if k.startswith(nombre) or nombre.startswith(k)]
    if candidatos and all(abs(c - candidatos[0]) < 1e-9 for c in candidatos):
        return candidatos[0]
    return None


def _mismo_span(glifos, previo) -> bool:
    """True si ``glifos`` repite el span anterior (texto relleno+contorno o recorte)."""
    if previo is None or len(glifos) != len(previo):
        return False
    for g, h in zip(glifos, previo):
        if g[0] != h[0] or abs(g[2][0] - h[2][0]) > 5e-4 or abs(g[2][1] - h[2][1]) > 5e-4:
            return False
    return True


def _caracteres(pagina: pymupdf.Page, metricas: _MetricasFuentes, doctop0: float, numero: int,
                codificacion_type3: Optional[str] = None) -> List[Dict[str, Any]]:
    descents = metricas.por_nombre(pagina)
    # Fuentes cuyo texto se decodifica desde el código de carácter (en Type3,
    # MuPDF reporta el código como gid) con ``codificacion_type3``.
    decodificar = metricas.fuentes_type3_sin_unicode(pagina) if codificacion_type3 else set()
    # Se juntan las coordenadas sin redondear y se redondean al final, de una
    # vez con NumPy (round() por carácter era la mitad del tiempo).
    textos: List[str] = []
    fuentes: List[str] = []
    rectos: List[bool] = []
    x0s: List[float] = []
    x1s: List[float] = []
    tops: List[float] = []
    bottoms: List[float] = []
    previo = None

    for span in pagina.get_texttrace():
        glifos = span["chars"]
        if not glifos:
            continue
        # Texto con modo relleno+contorno (o con recorte) aparece en varios
        # spans consecutivos con los mismos glifos; pdfminer lo cuenta una vez.
        if _mismo_span(glifos, previo):
            continue
        previo = glifos

        cx, cy = span["dir"]
        # pdfminer: upright = a*d > 0 and b*c <= 0; para matrices de rotación
        # (lo único que distingue get_texttrace) equivale a cos(ángulo) != 0.
        upright = abs(cx) > 1e-6
        d_rel = _buscar_descent(span["font"], descents)
        if d_rel is None:
            d_rel = span["descender"]
        n = len(glifos)
        fuentes.extend([span["font"]] * n)
        rectos.extend([upright] * n)
        if decodificar and _fuente_en(span["font"], decodificar):
            textos.extend([bytes([g[1] & 0xFF]).decode(codificacion_type3, errors="replace") for g in glifos])
        else:
            textos.extend([chr(g[0]) if g[0] != 0xFFFD else f"(cid:{g[1]})" for g in glifos])

        if cx == 1.0 and cy == 0.0:
            # Camino rápido (texto horizontal, la inmensa mayoría): mismas
            # operaciones que el caso general con cx=1, cy=0.
            for _c, _g, (ox, oy), (bx0, by0, bx1, by1) in glifos:
                tam = by1 - by0
                if tam < 0.0:
                    tam = 0.0
                avance = bx1 - bx0
                if avance < 0.0:
                    avance = 0.0
                base = d_rel * tam
                x0s.append(ox)
                x1s.append(ox + avance)
                tops.append(oy - (base + tam))
                bottoms.append(oy - base)
            continue

        # Vector "hacia arriba" del texto (perpendicular a la dirección, en
        # coordenadas con y hacia abajo).
        ux, uy = cy, -cx
        acx, acy = abs(cx), abs(cy)
        det = acx * acx - acy * acy
        for _c, _g, (ox, oy), (bx0, by0, bx1, by1) in glifos:
            ancho, alto = bx1 - bx0, by1 - by0
            # La caja de get_texttrace es el rectángulo avance x 1 em rotado;
            # de su ancho/alto salen avance y tamaño vertical reales:
            #   ancho = avance*|cx| + tam*|cy| ;  alto = avance*|cy| + tam*|cx|
            if abs(det) > 1e-3:
                avance = max((ancho * acx - alto * acy) / det, 0.0)
                tam = max((alto * acx - ancho * acy) / det, 0.0)
            else:  # texto a ~45°: no se puede separar, aproximación
                avance = tam = max(ancho, alto) / (acx + acy)
            base = d_rel * tam
            xs, ys = [], []
            for u in (0.0, avance):
                for v in (base, base + tam):
                    xs.append(ox + u * cx + v * ux)
                    ys.append(oy + u * cy + v * uy)
            x0s.append(min(xs))
            x1s.append(max(xs))
            tops.append(min(ys))
            bottoms.append(max(ys))

    if not textos:
        return []
    # MuPDF da coordenadas en float32: se redondea para que caracteres de una
    # misma línea tengan exactamente el mismo top (como en pdfminer), ya que
    # varios extractores agrupan por igualdad exacta.
    coords = np.round(np.array([x0s, x1s, tops, bottoms], dtype=float), _DECIMALES)
    x0s, x1s, tops, bottoms = coords.tolist()
    anchos = (coords[1] - coords[0]).tolist()
    altos = (coords[3] - coords[2]).tolist()
    doctops = (coords[2] + doctop0).tolist()
    return [
        {
            "text": t,
            "x0": x0,
            "x1": x1,
            "top": top,
            "bottom": bottom,
            "doctop": doctop,
            "width": ancho,
            "height": alto,
            "size": alto if recto else ancho,
            "upright": recto,
            "fontname": fuente,
            "page_number": numero,
            "object_type": "char",
        }
        for t, x0, x1, top, bottom, doctop, ancho, alto, recto, fuente in zip(
            textos, x0s, x1s, tops, bottoms, doctops, anchos, altos, rectos, fuentes
        )
    ]


class PaginaPDF:
    """Subconjunto de ``pdfplumber.page.Page`` respaldado por PyMuPDF."""

    def __init__(self, documento: "DocumentoPDF", pagina: pymupdf.Page, doctop0: float):
        self._documento = documento
        self._pagina = pagina
        self._doctop0 = doctop0
        self._chars: Optional[List[Dict[str, Any]]] = None
        self._texto: Optional[str] = None
        rect = pagina.rect
        self.width = rect.width
        self.height = rect.height
        self.bbox = (0, 0, rect.width, rect.height)
        self.page_number = pagina.number + 1
        self._plumber = None
        if pagina.rotation or pagina.cropbox != pagina.mediabox:
            self._plumber = documento._pagina_pdfplumber(pagina.number)

    @property
    def chars(self) -> List[Dict[str, Any]]:
        if self._plumber is not None:
            return self._plumber.chars
        if self._chars is None:
            chars = _caracteres(self._pagina, self._documento._metricas, self._doctop0, self.page_number,
                                self._documento._codificacion_type3)
            sin_unicode = {c["fontname"] for c in chars if c["text"].startswith("(cid:")}
            if sin_unicode:
                seguras = self._documento._metricas.fuentes_cid_seguras(self._pagina)
                sin_unicode = {f for f in sin_unicode if not _fuente_en(f, seguras)}
            if sin_unicode:
                # Glifos sin mapeo Unicode en MuPDF en fuentes simples/Type3:
                # pdfminer a veces sí los resuelve (Encoding/Differences) o usa
                # otro número de cid, así que esa página se lee con pdfplumber
                # para no cambiar el texto.
                self._plumber = self._documento._pagina_pdfplumber(self._pagina.number)
                return self._plumber.chars
            self._chars = chars
        return self._chars

    def extract_text(self, **kwargs: Any) -> str:
        # Varios extractores piden el texto de la misma página más de una vez
        # (clasificar la página y luego buscar el periodo): se guarda el de
        # la llamada sin argumentos.
        if not kwargs and self._texto is not None:
            return self._texto
        if self._plumber is not None:
            texto = self._plumber.extract_text(**kwargs)
        else:
            defaults: Dict[str, Any] = {"layout_bbox": self.bbox}
            if "layout_width_chars" not in kwargs:
                defaults["layout_width"] = self.width
            if "layout_height_chars" not in kwargs:
                defaults["layout_height"] = self.height
            texto = _plumber_utils.chars_to_textmap(self.chars, **{**defaults, **kwargs}).as_string
        if not kwargs:
            self._texto = texto
        return texto

    def extract_text_simple(self, **kwargs: Any) -> str:
        return _plumber_utils.extract_text_simple(self.chars, **kwargs)

    def extract_words(self, **kwargs: Any) -> List[Dict[str, Any]]:
        return _plumber_utils.extract_words(self.chars, **kwargs)

    def within_bbox(self, bbox) -> "_Recorte":
        """Como pdfplumber: conserva los caracteres completamente dentro de ``bbox``."""
        x0, top, x1, bottom = bbox
        dentro = [
            c for c in self.chars
            if c["x0"] >= x0 and c["x1"] <= x1 and c["top"] >= top and c["bottom"] <= bottom
        ]
        return _Recorte(dentro, (x0, top, x1, bottom))


class _Recorte:
    """Resultado de ``within_bbox``: mismos métodos de texto sobre un subconjunto."""

    def __init__(self, chars: List[Dict[str, Any]], bbox):
        self.chars = chars
        self.bbox = bbox
        self.width = bbox[2] - bbox[0]
        self.height = bbox[3] - bbox[1]

    def extract_text(self, **kwargs: Any) -> str:
        defaults: Dict[str, Any] = {"layout_bbox": self.bbox}
        if "layout_width_chars" not in kwargs:
            defaults["layout_width"] = self.width
        if "layout_height_chars" not in kwargs:
            defaults["layout_height"] = self.height
        return _plumber_utils.chars_to_textmap(self.chars, **{**defaults, **kwargs}).as_string

    def extract_text_simple(self, **kwargs: Any) -> str:
        return _plumber_utils.extract_text_simple(self.chars, **kwargs)

    def extract_words(self, **kwargs: Any) -> List[Dict[str, Any]]:
        return _plumber_utils.extract_words(self.chars, **kwargs)


class DocumentoPDF:
    """Subconjunto de ``pdfplumber.PDF`` respaldado por PyMuPDF."""

    def __init__(self, ruta, codificacion_type3: Optional[str] = None):
        self._codificacion_type3 = codificacion_type3
        self._ruta = ruta
        self._doc = pymupdf.open(ruta)
        self._metricas = _MetricasFuentes(self._doc)
        self._plumber = None
        self._pages: Optional[List[PaginaPDF]] = None

    @property
    def pages(self) -> List[PaginaPDF]:
        if self._pages is None:
            paginas, doctop = [], 0.0
            for pagina in self._doc:
                paginas.append(PaginaPDF(self, pagina, doctop))
                doctop += pagina.rect.height
            self._pages = paginas
        return self._pages

    def _pagina_pdfplumber(self, indice: int):
        if self._plumber is None:
            import pdfplumber

            self._plumber = pdfplumber.open(self._ruta)
        return self._plumber.pages[indice]

    def close(self) -> None:
        self._doc.close()
        if self._plumber is not None:
            self._plumber.close()
            self._plumber = None

    def __enter__(self) -> "DocumentoPDF":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def abrir_pdf(ruta, codificacion_type3: Optional[str] = None) -> DocumentoPDF:
    """Reemplazo de ``pdfplumber.open`` para los extractores (ver docstring del módulo).

    ``codificacion_type3``: codec de Python (p. ej. ``"cp037"``, EBCDIC) con el
    que se decodifican los códigos de carácter de fuentes Type3 sin
    ``ToUnicode``. Algunos PDFs generados en mainframe (HSBC) guardan el texto
    así y, sin esto, tanto pdfminer como MuPDF entregan basura.
    """
    return DocumentoPDF(ruta, codificacion_type3)


def leer_texto_pdf(ruta, codificacion_type3: Optional[str] = None, por_pagina: bool = False) -> Union[str, List[str]]:
    """Texto del PDF, igual al de ``pdfplumber``'s ``extract_text()`` pero leído con PyMuPDF.

    Args:
        ruta: ruta del PDF.
        codificacion_type3: codec de Python con el que se decodifican las
            fuentes Type3 sin ``ToUnicode`` (p. ej. ``"cp037"`` para los
            estados de HSBC, que guardan el texto en EBCDIC). Sin él, ese
            texto sale ilegible.
        por_pagina: si es True regresa una lista con el texto de cada página;
            si no, todo el texto unido con saltos de línea.
    """
    with abrir_pdf(ruta, codificacion_type3) as pdf:
        paginas = [pagina.extract_text() or "" for pagina in pdf.pages]
    return paginas if por_pagina else "\n".join(paginas)
