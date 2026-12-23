import tempfile
import unittest
from pathlib import Path

from scripts import build_dist


class BuildDistTests(unittest.TestCase):
    def test_build_dist_copies_public_site_and_excludes_internal_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "dist"
            dest = build_dist.build_dist(build_dist.ROOT, output)

            for filename in build_dist.PUBLIC_FILES + build_dist.OPTIONAL_PUBLIC_FILES:
                self.assertTrue((dest / filename).is_file(), f"Falta {filename} en dist/")
            for dirname in build_dist.PUBLIC_DIRS:
                self.assertTrue((dest / dirname).is_dir(), f"Falta {dirname}/ en dist/")
            if (build_dist.ROOT / "assets").is_dir():
                self.assertTrue((dest / "assets").is_dir(), "Falta assets/ en dist/")
                self.assertTrue(
                    (dest / "assets" / "images" / "logo.webp").is_file(),
                    "Falta assets/images/logo.webp en dist/",
                )
                self.assertTrue(
                    (dest / "assets" / "images" / "logo-192.png").is_file(),
                    "Falta assets/images/logo-192.png en dist/",
                )
                self.assertFalse(
                    (dest / "assets" / "images" / "articles" / ".gitkeep").exists(),
                    ".gitkeep no debe copiarse en dist/",
                )
            for forbidden in build_dist.FORBIDDEN_ENTRIES:
                self.assertFalse(
                    (dest / forbidden).exists(),
                    f"Artefacto interno {forbidden} no debe existir en dist/",
                )

            robots = (dest / "robots.txt").read_text(encoding="utf-8")
            self.assertIn("https://geopolitycs.com/sitemap.xml", robots)

            page_404 = (dest / "404.html").read_text(encoding="utf-8")
            self.assertIn("ERROR 404", page_404)
            self.assertIn("https://geopolitycs.com/og-image.png", page_404)
            self.assertIn('href="/favicon.svg?v=', page_404)
            self.assertIn('href="/styles.css?v=', page_404)


if __name__ == "__main__":
    unittest.main()
