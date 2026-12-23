"""Utilidades deterministas y auditables para imágenes locales CC0 / Dominio Público en WebP."""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from PIL import Image, ImageOps

from eje_global import SITE_URL

ARTICLES_IMAGES_REL_DIR = "assets/images/articles"

ALLOWED_IMAGE_LICENSES: tuple[str, ...] = (
    "CC0",
    "Public Domain",
    "PD-USGov",
    "Pexels",
    "Unsplash",
    "Pixabay",
)
ALLOWED_IMAGE_LICENSE_SET: frozenset[str] = frozenset(ALLOWED_IMAGE_LICENSES)
_CANONICAL_LICENSE_MAP: dict[str, str] = {
    lic.lower(): lic for lic in ALLOWED_IMAGE_LICENSES
}

DEFAULT_MAX_WIDTH = 1200
DEFAULT_WEBP_QUALITY = 81
DEFAULT_FALLBACK_WIDTH = 1200
DEFAULT_FALLBACK_HEIGHT = 675
MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024  # 25 MiB

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,180}$")


def normalize_license(raw: str | None) -> str:
    """Normaliza la licencia contra la lista blanca CC0 / Dominio Público o lanza ValueError."""
    cleaned = (raw or "").strip()
    canonical = _CANONICAL_LICENSE_MAP.get(cleaned.lower())
    if canonical is None:
        allowed = ", ".join(ALLOWED_IMAGE_LICENSES)
        raise ValueError(
            f"Licencia de imagen no permitida: '{cleaned}'. "
            f"Valores permitidos: {allowed}."
        )
    return canonical


def is_allowed_license(raw: str | None) -> bool:
    """Devuelve True si la licencia coincide exactamente con la lista blanca permitida."""
    return (raw or "").strip() in ALLOWED_IMAGE_LICENSE_SET


def is_valid_http_url(url: str | None) -> bool:
    """Valida que una URL de origen sea http(s) con host válido."""
    cleaned = (url or "").strip()
    if not cleaned:
        return False
    parsed = urlparse(cleaned)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def sanitize_slug(slug: str) -> str:
    """Valida que el slug sea un nombre de archivo seguro para `<slug>.webp`."""
    cleaned = (slug or "").strip()
    if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ValueError(f"Slug inválido para nombre de imagen: '{slug}'.")
    if not _SLUG_RE.match(cleaned):
        raise ValueError(
            f"Slug inválido para nombre de imagen: '{slug}'. "
            "Use solo minúsculas ASCII, dígitos, guiones o guiones bajos."
        )
    return cleaned


def is_external_image_ref(path_str: str | None) -> bool:
    """Detecta referencias externas o hotlinks (http/https/protocol-relative/data)."""
    cleaned = (path_str or "").strip().lower()
    return cleaned.startswith(("http://", "https://", "//", "data:"))


def is_safe_local_webp_path(path_str: str | None) -> bool:
    """Comprueba que `image.path` sea una ruta relativa local segura con extensión `.webp`."""
    cleaned = (path_str or "").strip()
    if not cleaned or is_external_image_ref(cleaned):
        return False
    if cleaned.startswith("/") or "\\" in cleaned:
        return False
    parts = cleaned.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return False
    return cleaned.lower().endswith(".webp")


def resolve_local_image_file(repo_root: Path, rel_path: str) -> Path | None:
    """Resuelve una ruta relativa local dentro de `repo_root` evitando path traversal."""
    if not is_safe_local_webp_path(rel_path):
        return None
    root_resolved = Path(repo_root).resolve()
    candidate = (root_resolved / rel_path).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError:
        return None
    return candidate


def read_image_dimensions(image_path: Path) -> tuple[int, int] | None:
    """Lee `(width, height)` reales de un archivo de imagen local usando Pillow."""
    if not image_path.is_file():
        return None
    try:
        with Image.open(image_path) as img:
            width, height = img.size
            if width > 0 and height > 0:
                return int(width), int(height)
    except Exception:
        return None
    return None


def convert_bytes_to_clean_webp(
    raw_bytes: bytes,
    dest_path: Path,
    *,
    max_width: int = DEFAULT_MAX_WIDTH,
    quality: int = DEFAULT_WEBP_QUALITY,
) -> tuple[int, int]:
    """Convierte una imagen a WebP optimizado, redimensionando <= `max_width` y sin EXIF."""
    if max_width < 1:
        raise ValueError("max_width debe ser un entero positivo.")
    if not (1 <= quality <= 100):
        raise ValueError("quality debe estar entre 1 y 100.")

    with Image.open(io.BytesIO(raw_bytes)) as opened:
        # Aplicar orientación EXIF antes de eliminar todos los metadatos.
        transposed = ImageOps.exif_transpose(opened)
        has_alpha = (
            "A" in transposed.getbands()
            or "transparency" in transposed.info
        )
        target_mode = "RGBA" if has_alpha else "RGB"
        converted = transposed.convert(target_mode)

        if converted.width > max_width:
            new_height = max(1, round(converted.height * (max_width / converted.width)))
            converted = converted.resize((max_width, new_height), Image.Resampling.LANCZOS)

        # Reconstruir buffer de píxeles limpio para eliminar EXIF/XMP/IPTC innecesarios.
        clean = Image.frombytes(converted.mode, converted.size, converted.tobytes())
        width, height = clean.size

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        clean.save(dest_path, format="WEBP", quality=quality, method=6)

    return int(width), int(height)


def _extract_image_fields(image: Any) -> dict[str, Any] | None:
    if image is None:
        return None
    if isinstance(image, dict):
        return image
    if hasattr(image, "model_dump"):
        return image.model_dump(mode="python")
    return None


def validate_image_metadata(
    image: Any,
    *,
    label: str,
    repo_root: Path | None = None,
    dist_root: Path | None = None,
    check_exists: bool = True,
    check_dist: bool = False,
) -> list[str]:
    """Valida los metadatos de imagen de un evento/artículo y la existencia del `.webp`."""
    if image is None:
        return []

    fields = _extract_image_fields(image)
    if fields is None:
        return [f"{label}: el campo image debe ser un objeto JSON válido."]

    errors: list[str] = []
    path_str = str(fields.get("path") or "").strip()
    alt = str(fields.get("alt") or "").strip()
    license_str = str(fields.get("license") or "").strip()
    origin_url = str(fields.get("origin_url") or "").strip()

    if not path_str:
        errors.append(f"{label}: image.path no puede estar vacío.")
    elif is_external_image_ref(path_str):
        errors.append(
            f"{label}: image.path ('{path_str}') no permite hotlinking externo; "
            f"debe apuntar a un archivo .webp local en {ARTICLES_IMAGES_REL_DIR}/."
        )
    elif not is_safe_local_webp_path(path_str):
        errors.append(
            f"{label}: image.path ('{path_str}') debe ser una ruta relativa local válida terminada en .webp."
        )
    else:
        if check_exists and repo_root is not None:
            resolved = resolve_local_image_file(repo_root, path_str)
            if resolved is None or not resolved.is_file():
                errors.append(
                    f"{label}: falta el archivo WebP referenciado en image.path ('{path_str}')."
                )
        if check_dist and dist_root is not None and dist_root.exists():
            dist_file = resolve_local_image_file(dist_root, path_str)
            if dist_file is None or not dist_file.is_file():
                errors.append(
                    f"{label}: falta la imagen pública en dist/ para image.path ('{path_str}')."
                )

    if not is_allowed_license(license_str):
        allowed = ", ".join(ALLOWED_IMAGE_LICENSES)
        errors.append(
            f"{label}: image.license ('{license_str}') no está en la lista blanca permitida ({allowed})."
        )

    if not alt:
        errors.append(f"{label}: image.alt es obligatorio y no puede estar vacío.")

    if origin_url and not is_valid_http_url(origin_url):
        errors.append(
            f"{label}: image.origin_url ('{origin_url}') debe ser una URL http(s) válida."
        )

    return errors


def resolve_render_image(
    image: Any,
    *,
    root: Path,
    rel_root: str,
    build_version: str = "",
    fallback_alt: str = "",
) -> dict[str, Any] | None:
    """Resuelve los atributos listos para plantilla Jinja2 solo si el `.webp` existe localmente."""
    fields = _extract_image_fields(image)
    if not fields:
        return None

    path_str = str(fields.get("path") or "").strip()
    resolved = resolve_local_image_file(root, path_str)
    if resolved is None or not resolved.is_file():
        return None

    raw_w = fields.get("width")
    raw_h = fields.get("height")
    width: int | None = int(raw_w) if isinstance(raw_w, int) and raw_w > 0 else None
    height: int | None = int(raw_h) if isinstance(raw_h, int) and raw_h > 0 else None

    if width is None or height is None:
        dims = read_image_dimensions(resolved)
        if dims is not None:
            width, height = dims
        else:
            width, height = DEFAULT_FALLBACK_WIDTH, DEFAULT_FALLBACK_HEIGHT

    src = f"{rel_root}{path_str}"
    if build_version:
        src = f"{src}?v={build_version}"

    alt = str(fields.get("alt") or "").strip() or fallback_alt
    source = str(fields.get("source") or "").strip()
    license_str = str(fields.get("license") or "").strip()
    origin_url = str(fields.get("origin_url") or "").strip()
    if origin_url and not is_valid_http_url(origin_url):
        origin_url = ""

    return {
        "path": path_str,
        "src": src,
        "abs_url": f"{SITE_URL}/{path_str}",
        "alt": alt,
        "source": source,
        "license": license_str,
        "origin_url": origin_url,
        "width": width,
        "height": height,
    }
