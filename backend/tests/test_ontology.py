import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from ontology import load_ontology


class LoadOntologyTests(unittest.TestCase):
    def test_replaces_default_graph_using_rdf_xml_and_basic_auth(self):
        with tempfile.TemporaryDirectory() as directory:
            ontology_path = Path(directory) / "ontology.rdf"
            ontology_path.write_bytes(b"<rdf:RDF />")

            with patch("ontology.urlopen") as urlopen:
                load_ontology(
                    ontology_path=str(ontology_path),
                    dataset_url="http://fuseki:3030/TADS_2026_2/",
                    username="admin",
                    password="secret",
                    retry_attempts=1,
                )

        request = urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "http://fuseki:3030/TADS_2026_2/data?default",
        )
        self.assertEqual(request.get_method(), "PUT")
        self.assertEqual(request.get_header("Content-type"), "application/rdf+xml")
        self.assertEqual(request.data, b"<rdf:RDF />")
        self.assertEqual(request.get_header("Authorization"), "Basic YWRtaW46c2VjcmV0")

    def test_retries_until_fuseki_is_available(self):
        with tempfile.TemporaryDirectory() as directory:
            ontology_path = Path(directory) / "ontology.rdf"
            ontology_path.write_bytes(b"<rdf:RDF />")

            with patch(
                "ontology.urlopen",
                side_effect=[URLError("not ready"), MagicMock()],
            ) as urlopen, patch("ontology.time.sleep"):
                load_ontology(
                    ontology_path=str(ontology_path),
                    dataset_url="http://fuseki:3030/TADS_2026_2",
                    username="admin",
                    password=None,
                    retry_attempts=2,
                )

        self.assertEqual(urlopen.call_count, 2)
