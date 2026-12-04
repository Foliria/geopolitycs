import tempfile
import unittest
from pathlib import Path

from scripts import build_dist


class BuildDistTests(unittest.TestCase):
    def test_build_dist_copies_public_site_and_excludes_internal_files(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "dist"
            dest = build_dist.build_dist(build_dist.ROOT, output)

            for filename in build_dist.PUBLIC_FILES:
                self.assertTrue((dest / filename).is_file(), f"Falta {filename} en dist/")
            for dirname in build_dist.PUBLIC_DIRS:
                self.assertTrue((dest / dirname).is_dir(), f"Falta {dirname}/ en dist/")
            for forbidden in build_dist.FORBIDDEN_ENTRIES:
                self.assertFalse(
                    (dest / forbidden).exists(),
                    f"Artefacto interno {forbidden} no debe existir en dist/",
                )

            robots = (dest / "robots.txt").read_text(encoding="utf-8")
            self.assertIn("https://geopolitycs.com/sitemap.xml", robots)


if __name__ == "__main__":
    unittest.main()
