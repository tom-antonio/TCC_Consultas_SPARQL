import os
import unittest
from unittest.mock import Mock

os.environ.setdefault("GROQ_API_KEY", "test-key")

from llm_pipeline import LLMPipeline


class PeriodScopeTests(unittest.TestCase):
    def setUp(self):
        self.pipeline = LLMPipeline.__new__(LLMPipeline)
        self.pipeline.fuseki = Mock()

    def set_discipline(self, iri, label):
        self.set_disciplines((iri, label))

    def set_disciplines(self, *disciplines):
        self.pipeline.fuseki.execute_query.return_value = {
            "success": True,
            "data": [
                {
                    "disciplina": {"value": iri},
                    "label": {"value": label},
                }
                for iri, label in disciplines
            ],
        }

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

    def test_semester_count_includes_periods_without_aula_instances(self):
        question = "Quantos semestres o curso de TADS possui?"
        query = self.pipeline._build_deterministic_query(question)

        answer = self.pipeline.generate_natural_response(
            question,
            [{"qtdSemestres": "6"}],
        )

        self.assertIn("COUNT(DISTINCT ?periodo) AS ?qtdSemestres", query)
        self.assertNotIn("FILTER EXISTS", query)
        self.assertEqual(answer, "O curso de TADS possui 6 semestres.")

    def test_schedule_query_joins_the_turma_from_each_lesson(self):
        query = self.pipeline._build_deterministic_query(
            "Quais disciplinas têm aula na segunda-feira às 19h?"
        )

        self.assertIn("?aula :pertenceATurma ?turma .", query)

    def test_teacher_question_uses_named_discipline_and_aula_relation(self):
        self.set_discipline(
            "http://example.test#disRede",
            "Redes de Computadores",
        )

        query = self.pipeline._build_deterministic_query(
            "Qual professor ministra a disciplina de Redes de Computadores?"
        )

        self.assertIn("VALUES ?disciplina { <http://example.test#disRede> }", query)
        self.assertIn(":ministradaPor ?professor", query)
        self.assertIn("?nomeProfessor", query)

    def test_who_is_teacher_question_resolves_discipline_not_professor_name(self):
        question = "Quem é o professor da disciplina de Banco de Dados I?"
        self.set_discipline(
            "http://example.test#disBancoI",
            "Banco de Dados I",
        )

        query = self.pipeline._build_deterministic_query(question)
        response = self.pipeline.generate_natural_response(
            question,
            [
                {
                    "nomeDisciplina": "Banco de Dados I",
                    "nomeProfessor": "Sérgio Henrique de Almeida",
                }
            ],
        )

        self.assertIn("VALUES ?disciplina { <http://example.test#disBancoI> }", query)
        self.assertIn("Sérgio Henrique de Almeida", response)
        self.assertIn("Banco de Dados I", response)

    def test_teacher_question_without_discipline_word_resolves_tcc_ii(self):
        question = "Quem é o professor de TCC II?"
        self.set_disciplines(
            (
                "http://example.test#disTCCI",
                "Trabalho de Conclusão de Curso I",
            ),
            (
                "http://example.test#disTCCII",
                "Trabalho de Conclusão de Curso II",
            ),
        )

        query = self.pipeline._build_deterministic_query(question)
        response = self.pipeline.generate_natural_response(
            question,
            [
                {
                    "nomeDisciplina": "Trabalho de Conclusão de Curso II",
                    "nomeProfessor": "Sérgio Henrique de Almeida",
                }
            ],
        )

        self.assertIn("VALUES ?disciplina { <http://example.test#disTCCII> }", query)
        self.assertIn("Sérgio Henrique de Almeida", response)
        self.assertIn("Trabalho de Conclusão de Curso II", response)

    def test_discipline_alias_resolves_days_from_aula_instances(self):
        self.set_disciplines(
            (
                "http://example.test#disTCCI",
                "Trabalho de Conclusão de Curso I",
            ),
            (
                "http://example.test#disTCCII",
                "Trabalho de Conclusão de Curso II",
            ),
        )

        query = self.pipeline._build_deterministic_query(
            "A disciplina de TCC II é ministrada em quais dias?"
        )

        self.assertIn("VALUES ?disciplina { <http://example.test#disTCCII> }", query)
        self.assertIn(":ocorreNoDia ?dia", query)
        self.assertIn(":pertenceATurma ?turma", query)

    def test_teacher_response_answers_who_ministrates_named_discipline(self):
        response = self.pipeline.generate_natural_response(
            "Qual professor ministra a disciplina de Redes de Computadores?",
            [
                {
                    "nomeDisciplina": "Redes de Computadores",
                    "nomeProfessor": "Eliane Raimann",
                }
            ],
        )

        self.assertIn("Redes de Computadores", response)
        self.assertIn("Eliane Raimann", response)

    def test_days_response_deduplicates_days_when_times_were_not_asked(self):
        response = self.pipeline.generate_natural_response(
            "A disciplina de TCC II é ministrada em quais dias?",
            [
                {
                    "nomeDisciplina": "Trabalho de Conclusão de Curso II",
                    "diaSemana": "Terça-Feira",
                    "horaInicio": "19:00",
                    "horaFim": "20:30",
                },
                {
                    "nomeDisciplina": "Trabalho de Conclusão de Curso II",
                    "diaSemana": "Terça-Feira",
                    "horaInicio": "20:45",
                    "horaFim": "22:15",
                },
                {
                    "nomeDisciplina": "Trabalho de Conclusão de Curso II",
                    "diaSemana": "Sábado",
                    "horaInicio": "07:00",
                    "horaFim": "08:30",
                },
            ],
        )

        self.assertEqual(response.count("Terça-Feira"), 1)
        self.assertEqual(response.count("Sábado"), 1)
        self.assertNotIn("19:00", response)
