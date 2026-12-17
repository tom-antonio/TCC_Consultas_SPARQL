import os
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("GROQ_API_KEY", "test-key")

from llm_pipeline import LLMPipeline


class SparqlValidationTests(unittest.TestCase):
    def setUp(self):
        self.pipeline = LLMPipeline.__new__(LLMPipeline)
        self.pipeline.fuseki = Mock()
        self.pipeline.fuseki.execute_query.return_value = {
            "success": True,
            "data": [],
            "error": None,
        }
        self.pipeline.fuseki.format_bindings_to_clean_json.return_value = [
            {"name": "TADS"}
        ]

    def run_pipeline_with_query(self, query):
        with (
            patch.object(self.pipeline, "generate_sparql", return_value=query),
            patch.object(
                self.pipeline,
                "generate_natural_response",
                return_value="Resposta gerada",
            ) as generate_response,
        ):
            result = self.pipeline.run("Pergunta de teste", verbose=False)
        return result, generate_response

    def test_valid_select_query_is_sent_to_fuseki(self):
        query = """PREFIX : <http://www.semanticweb.org/luan/ontologies/2026/8/untitled-ontology-6#>
SELECT ?name WHERE { ?s :nomeProfessor ?name }"""

        result, generate_response = self.run_pipeline_with_query(query)

        self.pipeline.fuseki.execute_query.assert_called_once_with(query)
        generate_response.assert_called_once_with(
            "Pergunta de teste",
            [{"name": "TADS"}],
        )
        self.assertEqual(result["final_answer"], "Resposta gerada")

    def test_invalid_syntax_is_rejected_before_fuseki(self):
        result, generate_response = self.run_pipeline_with_query("SELECT WHERE {")

        self.pipeline.fuseki.execute_query.assert_not_called()
        generate_response.assert_not_called()
        self.assertEqual(
            result["error"],
            "A consulta SPARQL gerada possui sintaxe inválida.",
        )
        self.assertEqual(result["final_answer"], result["error"])

    def test_construct_query_is_rejected_before_fuseki(self):
        result, generate_response = self.run_pipeline_with_query(
            "CONSTRUCT { ?subject ?predicate ?object } "
            "WHERE { ?subject ?predicate ?object }"
        )

        self.pipeline.fuseki.execute_query.assert_not_called()
        generate_response.assert_not_called()
        self.assertEqual(
            result["error"],
            "Somente consultas SPARQL SELECT ou ASK podem ser executadas.",
        )

    def test_ask_query_is_allowed(self):
        query = "ASK WHERE { ?subject ?predicate ?object }"

        result, generate_response = self.run_pipeline_with_query(query)

        self.pipeline.fuseki.execute_query.assert_called_once_with(query)
        generate_response.assert_called_once()
        self.assertEqual(result["final_answer"], "Resposta gerada")

    def test_empty_query_is_rejected_before_fuseki(self):
        result, generate_response = self.run_pipeline_with_query("  \n ")

        self.pipeline.fuseki.execute_query.assert_not_called()
        generate_response.assert_not_called()
        self.assertEqual(
            result["error"],
            "A consulta SPARQL gerada está vazia.",
        )


if __name__ == "__main__":
    unittest.main()
