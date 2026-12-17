import unittest
from unittest.mock import Mock, patch

from SPARQLWrapper import GET, JSON

from fuseki_sparql import FusekiSparql


class FusekiSparqlTests(unittest.TestCase):
    def setUp(self):
        self.wrapper_patcher = patch("fuseki_sparql.SPARQLWrapper")
        self.wrapper_factory = self.wrapper_patcher.start()
        self.addCleanup(self.wrapper_patcher.stop)
        self.sparql = Mock()
        self.wrapper_factory.return_value = self.sparql
        self.client = FusekiSparql("http://fuseki:3030/TADS_2026_2/query")

    def set_response(self, response):
        self.sparql.query.return_value.convert.return_value = response

    def test_select_uses_read_only_endpoint_without_credentials(self):
        bindings = [{"name": {"type": "literal", "value": "TADS"}}]
        self.set_response({"results": {"bindings": bindings}})

        result = self.client.execute_query("SELECT ?name WHERE { ?s ?p ?name }")

        self.wrapper_factory.assert_called_once_with(
            "http://fuseki:3030/TADS_2026_2/query"
        )
        self.sparql.setCredentials.assert_not_called()
        self.sparql.setMethod.assert_called_once_with(GET)
        self.sparql.setReturnFormat.assert_called_once_with(JSON)
        self.assertEqual(result["data"], bindings)

    def test_ask_boolean_is_normalized_as_a_binding(self):
        self.set_response({"boolean": True})

        result = self.client.execute_query(
            "ASK WHERE { ?subject ?predicate ?object }"
        )

        self.assertTrue(result["success"])
        self.assertEqual(
            result["data"],
            [{"boolean": {"type": "literal", "value": "true"}}],
        )

    def test_update_query_is_rejected_before_sparqlwrapper_is_called(self):
        result = self.client.execute_query(
            "INSERT DATA { <urn:subject> <urn:predicate> <urn:object> }"
        )

        self.assertFalse(result["success"])
        self.sparql.setQuery.assert_not_called()
        self.sparql.query.assert_not_called()

    def test_construct_query_is_rejected_before_sparqlwrapper_is_called(self):
        result = self.client.execute_query(
            "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }"
        )

        self.assertFalse(result["success"])
        self.sparql.setQuery.assert_not_called()
        self.sparql.query.assert_not_called()


if __name__ == "__main__":
    unittest.main()
