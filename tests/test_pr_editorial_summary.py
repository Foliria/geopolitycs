"""Pruebas unitarias para la generación del resumen editorial legible en Pull Requests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.pr_editorial_summary import COMMENT_MARKER, build_editorial_pr_summary


class PrEditorialSummaryTests(unittest.TestCase):
    def test_builds_readable_markdown_for_new_events_and_dossiers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_dir = root / "archive" / "events" / "2026" / "12"
            ev_dir.mkdir(parents=True)
            ev_path = ev_dir / "11111111-2222-3333-4444-555555555555.json"
            ev_path.write_text(
                json.dumps(
                    {
                        "event_id": "11111111-2222-3333-4444-555555555555",
                        "slug": "2026-12-22-prueba-editorial",
                        "schema_version": 2,
                        "editorial_status": "published",
                        "headline": "Acuerdo energético bilateral refuerza corredores del Mediterráneo",
                        "event_summary": "Dos gobiernos firmaron un memorando para interconectar redes eléctricas, según EFE y Reuters.",
                        "informative_summary": "Dos gobiernos firmaron un memorando para interconectar redes eléctricas.",
                        "original_language": "es",
                        "route_to_global": False,
                        "event_date": "2026-12-22",
                        "primary_region": "europa-eurasia",
                        "region_label": "Europa y Eurasia",
                        "is_dossier": False,
                        "body": [
                            "Los ministerios de Energía firmaron un acuerdo el 22 de diciembre, según EFE y Reuters.",
                            "Ambos medios coinciden en el alcance técnico del corredor eléctrico.",
                            "La interconexión reduce vulnerabilidades de suministro y abre interrogantes de financiación.",
                        ],
                        "sources": [
                            {
                                "publisher_name": "Agencia EFE",
                                "url": "https://efe.com/nota-ejemplo",
                                "original_title": "Acuerdo eléctrico mediterráneo",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            md = build_editorial_pr_summary(
                cwd=root,
                changed_files=[
                    ("A", "archive/events/2026/12/11111111-2222-3333-4444-555555555555.json"),
                    ("A", "contenido/dossiers/corredor-malaca.md"),
                ],
            )
            self.assertIn(COMMENT_MARKER, md)
            self.assertIn("Acuerdo energético bilateral refuerza corredores del Mediterráneo", md)
            self.assertIn("[Agencia EFE](https://efe.com/nota-ejemplo)", md)
            self.assertIn("`contenido/dossiers/corredor-malaca.md`", md)
            self.assertIn("| Alertas de estilo Etapa 9 en este PR | **0** |", md)


if __name__ == "__main__":
    unittest.main()
