import os
import unittest

os.environ.setdefault("GROQ_API_KEY", "test-key")

from llm_pipeline import LLMPipeline


class PeriodScopeTests(unittest.TestCase):
    def setUp(self):
        self.pipeline = LLMPipeline.__new__(LLMPipeline)

    def test_deterministic_discipline_query_uses_turmas_with_lessons(self):
        query = self.pipeline._build_deterministic_query(
            "Quais disciplinas são ofertadas no TADS?"
        )

        self.assertIn("?turma :ofereceDisciplina ?disciplina", query)
        self.assertIn("FILTER EXISTS { ?aula :pertenceATurma ?turma . }", query)

    def test_period_specific_discipline_query_keeps_requested_period(self):
        query = self.pipeline._build_deterministic_query(
            "Quais disciplinas são ofertadas no 4º período?"
        )

        self.assertIn(":turma_TADS_4Periodo :ofereceDisciplina", query)
        self.assertIn("?aula :pertenceATurma :turma_TADS_4Periodo", query)

    def test_schedule_query_joins_the_turma_from_each_lesson(self):
        query = self.pipeline._build_deterministic_query(
            "Quais disciplinas têm aula na segunda-feira às 19h?"
        )

        self.assertIn("?aula :pertenceATurma ?turma .", query)
