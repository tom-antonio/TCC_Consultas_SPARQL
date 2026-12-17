import json
import re
import unicodedata
from groq import Groq
from config import GROQ_API_KEY, FUSEKI_QUERY_URL, GROQ_MODEL
from fuseki_sparql import FusekiSparql, validate_sparql_query
from prompt import build_sparql_prompt, build_response_prompt

class LLMPipeline:
    def __init__(self, model_name: str = GROQ_MODEL):
        """
        Inicializa a pipeline integrando a API do Groq com o Fuseki.
        """
        self.client = Groq(api_key=GROQ_API_KEY)
        self.fuseki = FusekiSparql(endpoint_url=FUSEKI_QUERY_URL)
        self.model_name = model_name

    def _normalize_question(self, text: str) -> str:
        normalized = unicodedata.normalize("NFKD", text.lower())
        return "".join(char for char in normalized if not unicodedata.combining(char))

    def _normalize_name(self, text: str) -> str:
        normalized = unicodedata.normalize("NFKD", text.lower())
        normalized = "".join(char for char in normalized if not unicodedata.combining(char))
        return " ".join(normalized.split())

    def _is_tads_course_question(self, normalized_question: str) -> bool:
        if re.search(r"\b(?:tads|ads)\b", normalized_question):
            return True
        return all(
            term in normalized_question
            for term in ("tecnologia", "analise", "desenvolvimento", "sistema")
        )

    def _extract_period_number(self, normalized_question: str) -> str | None:
        period_match = re.search(
            r"\b([1-6])(?:\s*[oaº°])?\s*periodo\b",
            normalized_question,
        )
        if period_match:
            return period_match.group(1)
        for ordinal_name, number in {
            "primeiro": "1",
            "segundo": "2",
            "terceiro": "3",
            "quarto": "4",
            "quinto": "5",
            "sexto": "6",
        }.items():
            if ordinal_name in normalized_question and "periodo" in normalized_question:
                return number
        return None

    def _query_uses_aula_data(self, sparql_query: str) -> bool:
        return bool(
            re.search(
                r"\baula\b|:(?:ocorreNoDia|ocorreEmHorario|ministraEm|pertenceATurma)\b",
                sparql_query,
                re.IGNORECASE,
            )
        )

    def _find_matching_discipline(
        self,
        normalized_question: str,
        prefixes: str,
    ) -> tuple[str, str] | None:
        result = self.fuseki.execute_query(prefixes + """
SELECT DISTINCT ?disciplina ?label ?nomeLegado
WHERE {
  VALUES ?classe { :Disciplina :DisciplinaTCC :DisciplinaProjInter }
  ?disciplina a ?classe .
  OPTIONAL { ?disciplina rdfs:label ?label . }
  OPTIONAL { ?disciplina :nomeDisciplina ?nomeLegado . }
}
""")
        if not result["success"]:
            raise RuntimeError(
                result.get("error") or "Não foi possível localizar a disciplina na ontologia."
            )

        matches = []
        for binding in result["data"]:
            iri = binding.get("disciplina", {}).get("value", "")
            if not iri:
                continue

            name = (
                binding.get("label", {}).get("value")
                or binding.get("nomeLegado", {}).get("value")
                or iri.rsplit("#", 1)[-1]
            )
            normalized_name = self._normalize_question(name)
            local_name = iri.rsplit("#", 1)[-1]
            if local_name.lower().startswith("dis"):
                local_name = local_name[3:]
            normalized_identifier = re.sub(
                r"[^a-z0-9]",
                "",
                self._normalize_question(local_name),
            )

            if (
                normalized_name in normalized_question
                or (
                    len(normalized_identifier) >= 4
                    and self._contains_identifier(
                        normalized_identifier,
                        normalized_question,
                    )
                )
            ):
                matches.append((iri, name))

        return matches[0] if len(matches) == 1 else None

    def _asks_for_teacher_of_discipline(self, normalized_question: str) -> bool:
        has_discipline_reference = "disciplina" in normalized_question or (
            "quem e o professor de " in normalized_question
            and not self._is_tads_course_question(normalized_question)
        )
        return has_discipline_reference and (
            "qual professor" in normalized_question
            or "que professor" in normalized_question
            or "quem e o professor" in normalized_question
            or (
                "quem" in normalized_question
                and any(
                    verb in normalized_question
                    for verb in ("ministra", "ensina", "leciona")
                )
            )
        )

    def _asks_for_discipline_days(self, normalized_question: str) -> bool:
        return "disciplina" in normalized_question and any(
            phrase in normalized_question
            for phrase in ("quais dias", "que dias", "em que dia", "quando")
        )

    def _asks_for_semester_count(self, normalized_question: str) -> bool:
        return (
            self._is_tads_course_question(normalized_question)
            and "semestre" in normalized_question
            and any(
                term in normalized_question
                for term in ("quantos", "quantas", "quantidade")
            )
        )

    def _contains_identifier(self, identifier: str, normalized_question: str) -> bool:
        tokens = re.findall(r"[a-z0-9]+", normalized_question)
        for start in range(len(tokens)):
            candidate = ""
            for token in tokens[start:]:
                candidate += token
                if candidate == identifier:
                    return True
                if len(candidate) >= len(identifier):
                    break
        return False

    def _build_deterministic_query(self, user_question: str) -> str | None:
        """Resolve filtros comuns sem depender da LLM para evitar consultas amplas."""
        normalized = self._normalize_question(user_question)
        prefixes = """PREFIX : <http://www.semanticweb.org/luan/ontologies/2026/8/untitled-ontology-6#>
                        PREFIX owl: <http://www.w3.org/2002/07/owl#>
                        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
                        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
                        PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
                        """

        if self._asks_for_semester_count(normalized):
            return prefixes + """
SELECT (COUNT(DISTINCT ?periodo) AS ?qtdSemestres)
WHERE {
  ?periodo a :Periodo .
}
"""

        if self._asks_for_teacher_of_discipline(normalized):
            discipline = self._find_matching_discipline(normalized, prefixes)
            if discipline:
                discipline_iri, _ = discipline
                return prefixes + f"""
SELECT DISTINCT ?nomeDisciplina ?nomeProfessor
WHERE {{
  VALUES ?disciplina {{ <{discipline_iri}> }}
  ?aula :temDisciplina ?disciplina ;
        :ministradaPor ?professor ;
        :pertenceATurma ?turma .
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  OPTIONAL {{ ?professor rdfs:label ?labelProfessor . }}
  OPTIONAL {{ ?professor :nomeProfessor ?nomeLegadoProfessor . }}
  BIND(COALESCE(?labelProfessor, ?nomeLegadoProfessor) AS ?nomeProfessor)
}}
ORDER BY ?nomeProfessor
"""

        if (
            "professor" in normalized
            and self._is_tads_course_question(normalized)
            and not any(
                term in normalized
                for term in ("aula", "horario", "dia", "turno", "disciplina")
            )
        ):
            return prefixes + """
SELECT DISTINCT ?nomeProfessor
WHERE {
  ?aula :pertenceATurma ?turma ;
        :ministradaPor ?professor .
  OPTIONAL { ?professor rdfs:label ?labelProfessor . }
  OPTIONAL { ?professor :nomeProfessor ?nomeLegadoProfessor . }
  BIND(COALESCE(?labelProfessor, ?nomeLegadoProfessor) AS ?nomeProfessor)
  FILTER(BOUND(?nomeProfessor))
}
ORDER BY ?nomeProfessor
"""

        day_instances = {
            "segunda": ":diaSeg",
            "terca": ":diaTer",
            "quarta": ":diaQua",
            "quinta": ":diaQui",
            "sexta": ":diaSex",
            "sabado": ":diaSab",
            "domingo": ":diaDom",
        }
        requested_day = next(
            (name for name, instance in day_instances.items() if name in normalized),
            None,
        )
        period_number = self._extract_period_number(normalized)
        time_match = re.search(
            r"\b(\d{1,2})\s*(?:h|:\s*(\d{2}))"
            r"(?:\s*(?:ate|a|\-|\u2013|\u2014)\s*"
            r"(\d{1,2})\s*(?:h|:\s*(\d{2})))?",
            normalized,
        )
        if (
            "disciplina" in normalized
            and requested_day
            and time_match
        ):
            start_hour = time_match.group(1).zfill(2)
            start_minute = time_match.group(2) or "00"
            start_time = f"{start_hour}:{start_minute}"
            end_hour = time_match.group(3)
            end_minute = time_match.group(4)
            end_time = None
            if end_hour:
                end_time = f"{end_hour.zfill(2)}:{end_minute or '00'}"

            end_filter = ""
            if end_time:
                end_filter = f'FILTER(?horaInicio = "{start_time}" && ?horaFim = "{end_time}")'
            else:
                end_filter = f'FILTER(?horaInicio = "{start_time}")'

            day_instance = day_instances[requested_day]
            return prefixes + f"""
SELECT DISTINCT ?nomeDisciplina ?diaSemana ?horaInicio ?horaFim
WHERE {{
  ?aula :temDisciplina ?disciplina ;
        :ocorreNoDia {day_instance} ;
        :ocorreEmHorario ?horario .
  ?aula :pertenceATurma ?turma .
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  VALUES ?dia {{ {day_instance} }}
  ?dia :diaSemana ?diaSemana .
  ?horario :horaInicio ?horaInicio ;
           :horaFim ?horaFim .
  {end_filter}
}}
ORDER BY ?nomeDisciplina
"""

        workload_match = re.search(r"\b(\d{1,3})\s*h(?:oras?)?\b", normalized)
        if (
            workload_match
            and "disciplina" in normalized
            and not requested_day
            and not any(
                term in normalized
                for term in ("aula", "horario", "turno", "sala", "turma", "professor")
            )
        ):
            workload = workload_match.group(1)
            if period_number:
                period_pattern = (
                    f":turma_TADS_{period_number}Periodo "
                    ":ofereceDisciplina ?disciplina .\n"
                    "  FILTER EXISTS { "
                    f"?aula :pertenceATurma :turma_TADS_{period_number}Periodo ."
                    " }"
                )
            else:
                period_pattern = """?turma :ofereceDisciplina ?disciplina .
  FILTER EXISTS { ?aula :pertenceATurma ?turma . }"""
            return prefixes + f"""
SELECT DISTINCT ?nomeDisciplina ?cargaHoraria
WHERE {{
  {period_pattern}
  ?disciplina a :Disciplina ;
              :temCargaHoraria ?cargaHoraria .
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  FILTER(?cargaHoraria = {workload})
}}
ORDER BY ?nomeDisciplina
"""

        if self._asks_for_discipline_days(normalized):
            discipline = self._find_matching_discipline(normalized, prefixes)
            if discipline:
                discipline_iri, _ = discipline
                return prefixes + f"""
SELECT DISTINCT ?nomeDisciplina ?diaSemana ?horaInicio ?horaFim
WHERE {{
  VALUES ?disciplina {{ <{discipline_iri}> }}
  ?aula :temDisciplina ?disciplina ;
        :ocorreNoDia ?dia .
  ?aula :pertenceATurma ?turma .
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  ?dia :diaSemana ?diaSemana .
  OPTIONAL {{
    ?aula :ocorreEmHorario ?horario .
    ?horario :horaInicio ?horaInicio ;
             :horaFim ?horaFim .
  }}
}}
ORDER BY ?diaSemana ?horaInicio
"""

        room_instance = None
        if re.search(r"\btads\s*0*1\b", normalized) or "laboratorio tads 01" in normalized:
            room_instance = ":labI"
        elif re.search(r"\btads\s*0*2\b", normalized) or "laboratorio tads 02" in normalized:
            room_instance = ":labII"
        elif re.search(r"\btads\s*0*3\b", normalized) or "laboratorio tads 03" in normalized:
            room_instance = ":labIII"
        elif "laboratorio de redes" in normalized or "lab redes" in normalized:
            room_instance = ":labRedes"

        if room_instance and ("disciplina" in normalized or "turma" in normalized or "alocad" in normalized):
            return prefixes + f"""
SELECT DISTINCT ?nomeDisciplina ?turma
WHERE {{
  ?aula :ministraEm {room_instance} ;
        :temDisciplina ?disciplina ;
        :pertenceATurma ?turma .
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
}}
ORDER BY ?nomeDisciplina ?turma
"""

        if (
            "turma" in normalized
            and self._is_tads_course_question(normalized)
            and not any(
                term in normalized
                for term in ("aula", "horario", "dia", "disciplina", "sala")
            )
        ):
            period_filter = (
                f"FILTER(?periodo = :periodo{period_number})"
                if period_number
                else ""
            )
            return prefixes + f"""
SELECT DISTINCT ?turma ?periodo
WHERE {{
  ?turma a :Turma ;
         :pertencePeriodo ?periodo .
  {period_filter}
  FILTER EXISTS {{ ?aula :pertenceATurma ?turma . }}
}}
ORDER BY ?periodo ?turma
"""

        if (
            "periodo" in normalized
            and not any(
                term in normalized
                for term in (
                    "disciplina",
                    "turma",
                    "aula",
                    "horario",
                    "dia",
                    "professor",
                    "sala",
                    "turno",
                )
            )
        ):
            period_filter = (
                f"VALUES ?periodo {{ :periodo{period_number} }}"
                if period_number
                else ""
            )
            return prefixes + f"""
SELECT DISTINCT ?periodo
WHERE {{
  ?periodo a :Periodo .
  {period_filter}
  FILTER EXISTS {{
    ?aula :pertenceATurma ?turma .
    ?turma :pertencePeriodo ?periodo .
  }}
}}
ORDER BY ?periodo
"""

        if (
            period_number
            and "disciplina" in normalized
            and not any(
                term in normalized
                for term in ("aula", "horario", "dia", "sala", "turno", "professor")
            )
        ):
            return prefixes + f"""
SELECT DISTINCT ?nomeDisciplina ?cargaHoraria
WHERE {{
  :turma_TADS_{period_number}Periodo :ofereceDisciplina ?disciplina .
  FILTER EXISTS {{
    ?aula :pertenceATurma :turma_TADS_{period_number}Periodo .
  }}
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  OPTIONAL {{ ?disciplina :temCargaHoraria ?cargaHoraria . }}
}}
"""

        if (
            "disciplina" in normalized
            and "professor" not in normalized
            and not requested_day
            and not any(
                term in normalized
                for term in (
                    "horario",
                    "aula",
                    "dia",
                    "turno",
                    "sala",
                    "turma",
                )
            )
        ):
            return prefixes + """
SELECT DISTINCT ?nomeDisciplina
WHERE {
  ?turma :ofereceDisciplina ?disciplina .
  FILTER EXISTS { ?aula :pertenceATurma ?turma . }
  OPTIONAL { ?disciplina rdfs:label ?labelDisciplina . }
  OPTIONAL { ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  FILTER(BOUND(?nomeDisciplina))
}
ORDER BY ?nomeDisciplina
"""

        professor_disciplines = re.search(
            r"(?:professor(?:a)?|pelo professor)\s+([a-z\u00c0-\u00ff]+)",
            normalized,
        )
        if (
            professor_disciplines
            and "disciplina" in normalized
            and not any(
                word in normalized
                for word in ("horario", "dia", "mesmo", "aula")
            )
        ):
            professor_name = professor_disciplines.group(1)
            professor_inventory = self.fuseki.execute_query(prefixes + """
SELECT DISTINCT ?professor ?nomeProfessor
WHERE {
  ?aula :pertenceATurma ?turma ;
        :ministradaPor ?professor .
  ?professor :nomeProfessor ?nomeLegado .
  OPTIONAL {{ ?professor rdfs:label ?labelProfessor . }}
  BIND(COALESCE(?labelProfessor, ?nomeLegado) AS ?nomeProfessor)
}
""")
            matched_iri = None
            matched_name = None
            if professor_inventory["success"]:
                normalized_search = self._normalize_name(professor_name)
                for binding in professor_inventory["data"]:
                    candidate_name = binding.get("nomeProfessor", {}).get("value", "")
                    normalized_candidate = self._normalize_name(candidate_name)
                    first_name = normalized_candidate.split()[0] if normalized_candidate else ""
                    if (
                        normalized_search
                        and (
                            normalized_search in normalized_candidate
                            or first_name == normalized_search
                        )
                    ):
                        matched_iri = binding["professor"]["value"]
                        matched_name = candidate_name
                        break
            if matched_iri:
                local_iri = "<" + matched_iri + ">"
                return prefixes + f"""
SELECT DISTINCT ?nomeProfessor ?nomeDisciplina ?cargaHoraria
WHERE {{
  ?aula :ministradaPor ?professor ;
        :temDisciplina ?disciplina ;
        :pertenceATurma ?turma .
  OPTIONAL {{ ?professor rdfs:label ?labelProfessor . }}
  OPTIONAL {{ ?professor :nomeProfessor ?nomeLegadoProfessor . }}
  BIND(COALESCE(?labelProfessor, ?nomeLegadoProfessor) AS ?nomeProfessor)
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  OPTIONAL {{ ?disciplina :temCargaHoraria ?cargaHoraria . }}
  VALUES ?professor {{ {local_iri} }}
}}
ORDER BY ?nomeDisciplina
"""

        professor_schedule = re.search(
            r"(?:professor(?:a)?|pelo professor)\s+([a-z\u00c0-\u00ff]+)",
            normalized,
        )
        if (
            professor_schedule
            and (
                "horario" in normalized
                or "dia" in normalized
                or "aula" in normalized
            )
        ):
            professor_name = professor_schedule.group(1)
            return prefixes + f"""
SELECT DISTINCT ?nomeProfessor ?nomeDisciplina ?diaSemana ?horaInicio ?horaFim
WHERE {{
  ?aula :ministradaPor ?prof ;
        :temDisciplina ?disciplina ;
        :ocorreNoDia ?dia ;
        :ocorreEmHorario ?horario .
  ?aula :pertenceATurma ?turma .
  OPTIONAL {{ ?prof rdfs:label ?labelProfessor . }}
  OPTIONAL {{ ?prof :nomeProfessor ?nomeLegadoProfessor . }}
  BIND(COALESCE(?labelProfessor, ?nomeLegadoProfessor) AS ?nomeProfessor)
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  ?dia :diaSemana ?diaSemana .
  ?horario :horaInicio ?horaInicio ;
           :horaFim ?horaFim .
  FILTER(REGEX(?nomeProfessor, "{professor_name}", "i"))
}}
ORDER BY ?diaSemana ?horaInicio
"""

        if (
            not professor_schedule
            and
            "professor" in normalized
            and (
                "mesmo dia" in normalized
                or "mesmo horario" in normalized
                or ("dia" in normalized and "horario" in normalized)
            )
        ):
            return prefixes + """
SELECT ?nomeProfessor ?diaSemana ?horaInicio
       (COUNT(DISTINCT ?aula) AS ?qtdAulas)
WHERE {
  ?aula a :Aula ;
        :ministradaPor ?prof ;
        :ocorreNoDia ?dia ;
        :ocorreEmHorario ?horario .
  ?aula :pertenceATurma ?turma .

  OPTIONAL {{ ?prof rdfs:label ?labelProfessor . }}
  OPTIONAL {{ ?prof :nomeProfessor ?nomeLegadoProfessor . }}
  BIND(COALESCE(?labelProfessor, ?nomeLegadoProfessor) AS ?nomeProfessor)
  ?dia :diaSemana ?diaSemana .
  ?horario :horaInicio ?horaInicio .
}
GROUP BY ?nomeProfessor ?diaSemana ?horaInicio
HAVING (COUNT(DISTINCT ?aula) > 1)
ORDER BY ?diaSemana ?horaInicio ?nomeProfessor
"""

        if (
            "disciplina" in normalized
            and (
                "mais de uma" in normalized
                or "mais de 1" in normalized
                or ("duas" in normalized and ("turma" in normalized or "bloco" in normalized))
                or ("turma" in normalized and "bloco" in normalized)
            )
        ):
            return prefixes + """
SELECT DISTINCT ?nomeDisciplina ?turma ?horario ?diaSemana ?horaInicio ?horaFim
WHERE {
  ?aula a :Aula ;
        :temDisciplina ?disciplina .
  ?aula :pertenceATurma ?turma .
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  OPTIONAL {
    ?aula :ocorreNoDia ?dia .
    ?dia :diaSemana ?diaSemana .
  }
  OPTIONAL {
    ?aula :ocorreEmHorario ?horario .
    ?horario :horaInicio ?horaInicio ;
             :horaFim ?horaFim .
  }
}
ORDER BY ?nomeDisciplina ?turma ?diaSemana ?horaInicio
"""

        if (
            self._is_tads_course_question(normalized)
            and "sala" in normalized
            and not any(
                term in normalized
                for term in (
                    "disciplina",
                    "turma",
                    "aula",
                    "horario",
                    "dia",
                    "turno",
                    "professor",
                )
            )
        ):
            return prefixes + """
SELECT DISTINCT ?nomeSala
WHERE {
  :cursoTADS :possuiSala ?sala .
  OPTIONAL { ?sala rdfs:label ?labelSala . }
  OPTIONAL { ?sala :nomeSala ?nomeLegadoSala . }
  BIND(COALESCE(?labelSala, ?nomeLegadoSala) AS ?nomeSala)
  FILTER(BOUND(?nomeSala))
}
ORDER BY ?nomeSala
"""

        day_instances = {
            "segunda": ":diaSeg",
            "terca": ":diaTer",
            "quarta": ":diaQua",
            "quinta": ":diaQui",
            "sexta": ":diaSex",
            "sabado": ":diaSab",
            "domingo": ":diaDom",
        }
        for day_name, day_instance in day_instances.items():
            if day_name in normalized and "professor" in normalized:
                return prefixes + f"""
SELECT DISTINCT ?nomeProfessor
WHERE {{
  ?aula :ocorreNoDia {day_instance} ;
        :ministradaPor ?professor ;
        :pertenceATurma ?turma .
  OPTIONAL {{ ?professor rdfs:label ?labelProfessor . }}
  OPTIONAL {{ ?professor :nomeProfessor ?nomeLegadoProfessor . }}
  BIND(COALESCE(?labelProfessor, ?nomeLegadoProfessor) AS ?nomeProfessor)
}}
ORDER BY ?nomeProfessor
"""
            if day_name in normalized and "disciplina" in normalized:
                if day_name == "sabado" and (
                    "matutino" in normalized
                    or "manha" in normalized
                ):
                    return prefixes + f"""
SELECT DISTINCT ?nomeDisciplina ?cargaHoraria ?horaInicio ?horaFim
WHERE {{
  ?aula :ocorreNoDia {day_instance} ;
        :temDisciplina ?disciplina ;
        :ocorreEmHorario ?horario ;
        :pertenceATurma ?turma .
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  OPTIONAL {{ ?disciplina :temCargaHoraria ?cargaHoraria . }}
  ?horario :horaInicio ?horaInicio ;
           :horaFim ?horaFim .
  VALUES ?horario {{
    :HorarioBlocoManhaI
    :HorarioBlocoManhaII
  }}
}}
ORDER BY ?horaInicio ?nomeDisciplina
"""
                if day_name == "sabado" and (
                    "vespertino" in normalized
                    or "tarde" in normalized
                    or "vesper" in normalized
                ):
                    return prefixes + f"""
SELECT DISTINCT ?nomeDisciplina ?cargaHoraria ?horaInicio ?horaFim
WHERE {{
  ?aula :ocorreNoDia {day_instance} ;
        :temDisciplina ?disciplina ;
        :ocorreEmHorario ?horario ;
        :pertenceATurma ?turma .
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  OPTIONAL {{ ?disciplina :temCargaHoraria ?cargaHoraria . }}
  ?horario :horaInicio ?horaInicio ;
           :horaFim ?horaFim .
  FILTER(REGEX(STR(?horaInicio), "^(14:|15:|17:)"))
}}
ORDER BY ?horaInicio ?nomeDisciplina
"""
                return prefixes + f"""
SELECT DISTINCT ?nomeDisciplina ?cargaHoraria
WHERE {{
  ?aula :ocorreNoDia {day_instance} ;
        :temDisciplina ?disciplina ;
        :pertenceATurma ?turma .
  OPTIONAL {{ ?disciplina rdfs:label ?labelDisciplina . }}
  OPTIONAL {{ ?disciplina :nomeDisciplina ?nomeLegadoDisciplina . }}
  BIND(COALESCE(?labelDisciplina, ?nomeLegadoDisciplina) AS ?nomeDisciplina)
  OPTIONAL {{ ?disciplina :temCargaHoraria ?cargaHoraria . }}
}}
"""

        if (
            "dia" in normalized
            and not any(
                term in normalized
                for term in (
                    "aula",
                    "disciplina",
                    "professor",
                    "horario",
                    "turma",
                    "sala",
                    "turno",
                )
            )
        ):
            return prefixes + """
SELECT DISTINCT ?diaSemana
WHERE {
  ?aula a :Aula ;
        :pertenceATurma ?turma ;
        :ocorreNoDia ?dia .
  ?dia a :Dia ;
       :diaSemana ?diaSemana .
}
ORDER BY ?diaSemana
"""

        if (
            "horario" in normalized
            and not any(
                term in normalized
                for term in (
                    "aula",
                    "disciplina",
                    "professor",
                    "dia",
                    "turma",
                    "sala",
                    "turno",
                )
            )
        ):
            return prefixes + """
SELECT DISTINCT ?horaInicio ?horaFim
WHERE {
  ?aula a :Aula ;
        :pertenceATurma ?turma ;
        :ocorreEmHorario ?horario .
  ?horario :horaInicio ?horaInicio ;
           :horaFim ?horaFim .
}
ORDER BY ?horaInicio
"""

        if (
            "turno" in normalized
            and not any(
                term in normalized
                for term in (
                    "aula",
                    "disciplina",
                    "professor",
                    "dia",
                    "horario",
                    "turma",
                    "sala",
                )
            )
        ):
            return prefixes + """
SELECT DISTINCT ?nomeTurno
WHERE {
  ?turno a :Turno ;
         :nomeTurno ?nomeTurno .
}
ORDER BY ?nomeTurno
"""

        if (
            "sala" in normalized
            and not any(
                term in normalized
                for term in (
                    "disciplina",
                    "turma",
                    "alocad",
                    "aula",
                    "horario",
                    "dia",
                    "turno",
                    "professor",
                )
            )
        ):
            return prefixes + """
SELECT DISTINCT ?nomeSala
WHERE {
  ?sala a :Sala .
  OPTIONAL { ?sala rdfs:label ?labelSala . }
  OPTIONAL { ?sala :nomeSala ?nomeLegadoSala . }
  BIND(COALESCE(?labelSala, ?nomeLegadoSala) AS ?nomeSala)
  FILTER(BOUND(?nomeSala))
}
ORDER BY ?nomeSala
"""

        return None

    def _clean_sparql_code(self, raw_text: str) -> str:
        """
        Extrai e limpa apenas o bloco de código SPARQL retornado pela LLM,
        removendo marcações de markdown do tipo ```sparql ... ```.
        """
        # Procura por blocos entre ```sparql e ```
        match = re.search(r"```(?:sparql)?\s*(.*?)\s*```", raw_text, re.DOTALL | re.IGNORECASE)
        if match:
            return match.group(1).strip()
        
        # Se não houver marcação markdown, remove apenas possíveis linhas soltas
        cleaned = raw_text.replace("```sparql", "").replace("```", "").strip()
        return cleaned

    def generate_sparql(self, user_question: str) -> str:
        """
        Etapa 1: Envia a pergunta do usuário para o Qwen via Groq e gera a consulta SPARQL.
        """
        deterministic_query = self._build_deterministic_query(user_question)
        if deterministic_query:
            return deterministic_query

        prompt = build_sparql_prompt(user_question)
        
        response = self.client.chat.completions.create(
            model=self.model_name,
            messages=[
                {
                    "role": "system",
                    "content": "Você é um gerador estrito de SPARQL. Responda APENAS com a consulta SPARQL executável, sem explicações em linguagem natural."
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            temperature=0.0 # Temperatura zero para maior precisão determinística na sintaxe SPARQL
        )
        
        raw_sparql = response.choices[0].message.content
        return self._clean_sparql_code(raw_sparql)

    def generate_natural_response(self, user_question: str, raw_data: list) -> str:
        """
        Etapa 3: Recebe os dados brutos obtidos no Fuseki e solicita à LLM a resposta final amigável.
        """
        normalized = self._normalize_question(user_question)

        if self._asks_for_semester_count(normalized):
            count = next(
                (
                    item.get("qtdSemestres")
                    for item in raw_data
                    if item.get("qtdSemestres") is not None
                ),
                None,
            )
            if count is None:
                return "Não foi possível determinar a quantidade de semestres do curso de TADS."
            return f"O curso de TADS possui {count} semestres."

        if self._asks_for_teacher_of_discipline(normalized):
            professor_names = list(dict.fromkeys(
                item.get("nomeProfessor")
                for item in raw_data
                if item.get("nomeProfessor")
            ))
            discipline_name = next(
                (
                    item.get("nomeDisciplina")
                    for item in raw_data
                    if item.get("nomeDisciplina")
                ),
                None,
            )
            if not professor_names:
                return "Não foram encontrados professores para a disciplina solicitada."
            teachers = ", ".join(professor_names)
            if discipline_name:
                return f"A disciplina {discipline_name} é ministrada por {teachers}."
            return f"A disciplina solicitada é ministrada por {teachers}."

        if (
            "professor" in normalized
            and self._is_tads_course_question(normalized)
            and not any(
                term in normalized
                for term in ("aula", "horario", "dia", "turno", "disciplina")
            )
        ):
            names = []
            for item in raw_data:
                name = item.get("nomeProfessor")
                if name and name not in names:
                    names.append(name)
            if not names:
                return "Não há professores cadastrados na ontologia do curso de TADS."
            lines = ["Professores cadastrados na ontologia do curso de TADS:", ""]
            lines.extend(f"- {name}" for name in names)
            return "\n".join(lines)

        professor_name_match = re.search(
            r"(?:professor(?:a)?|pelo professor)\s+([a-z\u00c0-\u00ff]+)",
            normalized,
        )
        if (
            raw_data
            and professor_name_match
            and "disciplina" in normalized
            and not any(
                word in normalized
                for word in ("horario", "dia", "quando", "aula")
            )
        ):
            professor_name = ""
            disciplines = []
            workloads = {}
            for item in raw_data:
                professor_name = professor_name or item.get("nomeProfessor", "")
                name = item.get("nomeDisciplina")
                if name and name not in disciplines:
                    disciplines.append(name)
                    workloads[name] = item.get("cargaHoraria")
            if disciplines:
                heading = (
                    f"As disciplinas ministradas pelo professor {professor_name} são:"
                    if professor_name
                    else "As disciplinas ministradas pelo professor são:"
                )
                lines = [heading, ""]
                for name in disciplines:
                    workload = workloads[name]
                    suffix = f" — carga horária: {workload} h" if workload else ""
                    lines.append(f"- {name}{suffix}")
                return "\n".join(lines)

        period_number = self._extract_period_number(normalized)

        day_name = None
        for name in ("segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"):
            if name in normalized:
                day_name = name
                break

        room_number = None
        room_label = None
        room_candidates = (
            (r"\btads\s*0*1\b", "1", "Laboratório TADS 01"),
            (r"\btads\s*0*2\b", "2", "Laboratório TADS 02"),
            (r"\btads\s*0*3\b", "3", "Laboratório TADS 03"),
        )
        for pattern, number, label in room_candidates:
            if re.search(pattern, normalized) or label.lower() in normalized:
                room_number = number
                room_label = label
                break
        if "laboratorio de redes" in normalized or "lab redes" in normalized:
            room_label = "Laboratório de Redes"


        workload_match = re.search(r"\b(\d{1,3})\s*h(?:oras?)?\b", normalized)
        if workload_match and "disciplina" in normalized:
            workload = workload_match.group(1)
            disciplines = []
            for item in raw_data:
                name = item.get("nomeDisciplina")
                if name and name not in disciplines:
                    disciplines.append(name)
            if disciplines:
                heading = f"Disciplinas com carga horária de {workload}h"
                if period_number:
                    heading += f" no {period_number}º período"
                lines = [heading + ":", ""]
                lines.extend(f"- {name}" for name in disciplines)
                return "\n".join(lines)
            return f"Não foram encontradas disciplinas com carga horária de {workload}h."

        professor_schedule = re.search(
            r"(?:professor(?:a)?|pelo professor)\s+([a-z\u00c0-\u00ff]+)",
            normalized,
        )
        if (
            raw_data
            and professor_schedule
            and (
                "horario" in normalized
                or "dia" in normalized
                or "aula" in normalized
            )
        ):
            entries = []
            professor_name = raw_data[0].get("nomeProfessor", professor_schedule.group(1))
            for item in raw_data:
                key = (
                    item.get("nomeDisciplina"),
                    item.get("diaSemana"),
                    item.get("horaInicio"),
                    item.get("horaFim"),
                )
                if key not in entries:
                    entries.append(key)
            if not entries:
                return f"Não foram encontradas aulas ministradas pelo professor {professor_name}."
            lines = [f"Horários e dias das aulas ministradas pelo professor {professor_name}:", ""]
            for discipline, day, start, end in entries:
                lines.append(f"- {discipline}: {day}, {start}–{end}")
            return "\n".join(lines)

        if (
            not professor_schedule
            and
            "professor" in normalized
            and (
                "mesmo dia" in normalized
                or "mesmo horario" in normalized
                or ("dia" in normalized and "horario" in normalized)
            )
        ):
            if not raw_data:
                return "Não foram encontrados professores inscritos em mais de uma disciplina no mesmo dia e horário."
            lines = [
                "Professores inscritos em mais de uma disciplina no mesmo dia e horário:",
                "",
            ]
            for item in raw_data:
                name = item.get("nomeProfessor")
                day = item.get("diaSemana")
                start = item.get("horaInicio")
                count = item.get("qtdAulas", "0")
                lines.append(
                    f"- {name}: {day}, início às {start} — {count} aulas distintas"
                )
            return "\n".join(lines)

        if (
            raw_data
            and room_label
            and ("disciplina" in normalized or "turma" in normalized or "alocad" in normalized)
        ):
            entries = []
            for item in raw_data:
                name = item.get("nomeDisciplina")
                turma = item.get("turma", "")
                turma = turma.rsplit("/", 1)[-1].rsplit("#", 1)[-1]
                turma = turma.replace("turma_TADS_", "TADS ").replace("Periodo", "º período")
                key = (name, turma)
                if name and key not in entries:
                    entries.append(key)
            if not entries:
                return f"Não foram encontradas disciplinas alocadas no {room_label}."
            lines = [f"Disciplinas e turmas alocadas no {room_label}:", ""]
            for name, turma in entries:
                lines.append(f"- {name} — {turma}")
            return "\n".join(lines)

        if (
            "disciplina" in normalized
            and (
                "mais de uma" in normalized
                or "mais de 1" in normalized
                or ("duas" in normalized and ("turma" in normalized or "bloco" in normalized))
                or ("turma" in normalized and "bloco" in normalized)
            )
        ):
            grouped = {}
            for item in raw_data:
                name = item.get("nomeDisciplina")
                if not name:
                    continue
                group = grouped.setdefault(
                    name,
                    {"turmas": set(), "blocos": set(), "faixas": set()},
                )
                turma = item.get("turma")
                if turma:
                    turma_iri = turma.rsplit("#", 1)[-1]
                    turma_match = re.search(r"turma_TADS_([1-6])Periodo", turma_iri)
                    turma_name = (
                        f"TADS {turma_match.group(1)}º período"
                        if turma_match
                        else turma_iri
                    )
                    group["turmas"].add(turma_name)
                horario = item.get("horario")
                if horario:
                    group["blocos"].add(horario)
                day = item.get("diaSemana")
                start = item.get("horaInicio")
                end = item.get("horaFim")
                if day or start or end:
                    group["faixas"].add((day or "", start or "", end or ""))

            repeated = {
                name: group
                for name, group in grouped.items()
                if len(group["turmas"]) > 1 or len(group["blocos"]) > 1
            }
            if not repeated:
                return (
                    "Não foram encontradas disciplinas ofertadas em mais de uma "
                    "turma ou bloco de horário nos dados disponíveis."
                )

            lines = [
                "Disciplinas ofertadas em mais de uma turma ou bloco de horário:",
                "",
            ]
            for name, group in sorted(repeated.items()):
                details = []
                if group["turmas"]:
                    turmas = ", ".join(sorted(group["turmas"]))
                    details.append(f"{len(group['turmas'])} turma(s): {turmas}")
                if group["blocos"]:
                    details.append(f"{len(group['blocos'])} blocos de horário")
                lines.append(f"- {name}: {'; '.join(details)}")
                for day, start, end in sorted(group["faixas"]):
                    if start and end:
                        day_text = f"{day}: " if day else ""
                        lines.append(f"  - {day_text}{start}–{end}")
            return "\n".join(lines)

        if (
            self._is_tads_course_question(normalized)
            and "sala" in normalized
            and not any(
                term in normalized
                for term in (
                    "disciplina",
                    "turma",
                    "aula",
                    "horario",
                    "dia",
                    "turno",
                    "professor",
                )
            )
        ):
            names = []
            for item in raw_data:
                name = item.get("nomeSala")
                if name and name not in names:
                    names.append(name)
            if not names:
                return "Não foram encontradas salas associadas ao curso de TADS."
            lines = ["As salas pertencentes ao curso de TADS são:", ""]
            lines.extend(f"- {name}" for name in names)
            return "\n".join(lines)

        if (
            raw_data
            and "professor" in normalized
            and "disciplina" in normalized
            and not day_name
        ):
            professor_name = raw_data[0].get("nomeProfessor", "")
            disciplines = []
            workloads = {}
            for item in raw_data:
                name = item.get("nomeDisciplina")
                if name and name not in disciplines:
                    disciplines.append(name)
                    workloads[name] = item.get("cargaHoraria")
            if not disciplines:
                return "Não foram encontradas disciplinas ministradas por esse professor."
            heading = (
                f"As disciplinas ministradas pelo professor {professor_name} são:"
                if professor_name
                else "As disciplinas ministradas pelo professor são:"
            )
            lines = [heading, ""]
            for name in disciplines:
                workload = workloads[name]
                suffix = f" — carga horária: {workload} h" if workload else ""
                lines.append(f"- {name}{suffix}")
            return "\n".join(lines)

        if raw_data and "professor" in normalized and day_name:
            labels = {
                "segunda": "segunda-feira",
                "terca": "terça-feira",
                "quarta": "quarta-feira",
                "quinta": "quinta-feira",
                "sexta": "sexta-feira",
                "sabado": "sábado",
                "domingo": "domingo",
            }
            names = []
            for item in raw_data:
                name = item.get("nomeProfessor")
                if name and name not in names:
                    names.append(name)
            if not names:
                return f"Não foram encontrados professores ministrando aula na {labels[day_name]}."
            lines = [f"Professores que ministram aula na {labels[day_name]}:", ""]
            lines.extend(f"- {name}" for name in names)
            return "\n".join(lines)

        if (
            raw_data
            and "disciplina" in normalized
            and "sabado" in normalized
            and ("matutino" in normalized or "manha" in normalized)
        ):
            names = []
            details_by_name = {}
            for item in raw_data:
                name = item.get("nomeDisciplina")
                if not name:
                    continue
                schedule = (
                    item.get("horaInicio"),
                    item.get("horaFim"),
                )
                if name not in names:
                    names.append(name)
                    details_by_name[name] = []
                if schedule not in details_by_name[name]:
                    details_by_name[name].append(schedule)
            if not names:
                return "Não foram encontradas disciplinas no período matutino de sábado."
            lines = ["As disciplinas que ocorrem aos sábados no período matutino são:", ""]
            for name in names:
                schedules = [
                    f"{start}–{end}"
                    for start, end in details_by_name[name]
                    if start and end
                ]
                suffix = f" ({', '.join(schedules)})" if schedules else ""
                lines.append(f"- {name}{suffix}")
            return "\n".join(lines)

        if (
            raw_data
            and "disciplina" in normalized
            and "sabado" in normalized
            and ("vespertino" in normalized or "tarde" in normalized or "vesper" in normalized)
        ):
            names = []
            workload_by_name = {}
            for item in raw_data:
                name = item.get("nomeDisciplina")
                if name and name not in names:
                    names.append(name)
                    workload_by_name[name] = item.get("cargaHoraria")
            if not names:
                return "Não foram encontradas disciplinas no período vespertino de sábado."
            lines = ["As disciplinas que ocorrem aos sábados no período vespertino são:", ""]
            for name in names:
                workload = workload_by_name[name]
                suffix = f" — carga horária: {workload} h" if workload else ""
                lines.append(f"- {name}{suffix}")
            lines.extend(["", "Horários vespertinos: 14:00–15:30, 15:45–17:15 e 17:30–19:00."])
            return "\n".join(lines)

        if self._asks_for_discipline_days(normalized):
            days = list(dict.fromkeys(
                item.get("diaSemana")
                for item in raw_data
                if item.get("diaSemana")
            ))
            if not days:
                return "Não foram encontrados dias para a disciplina solicitada."

            discipline_name = next(
                (
                    item.get("nomeDisciplina")
                    for item in raw_data
                    if item.get("nomeDisciplina")
                ),
                "solicitada",
            )
            if any(term in normalized for term in ("horario", "hora")):
                schedules = list(dict.fromkeys(
                    (
                        item.get("diaSemana"),
                        item.get("horaInicio"),
                        item.get("horaFim"),
                    )
                    for item in raw_data
                    if item.get("diaSemana")
                ))
                lines = [
                    f"A disciplina {discipline_name} é ministrada nos seguintes dias e horários:",
                    "",
                ]
                for day, start, end in schedules:
                    suffix = f", {start}–{end}" if start and end else ""
                    lines.append(f"- {day}{suffix}")
            else:
                lines = [
                    f"A disciplina {discipline_name} é ministrada nos seguintes dias:",
                    "",
                ]
                lines.extend(f"- {day}" for day in days)
            return "\n".join(lines)

        if "disciplina" in normalized and (period_number or day_name):
            if not raw_data:
                if period_number:
                    return f"Não foram encontradas disciplinas para o {period_number}º período."
                return "Não foram encontradas disciplinas para o dia solicitado."
            if period_number:
                heading = f"As disciplinas ofertadas para a turma do {period_number}º período são:"
            else:
                labels = {
                    "segunda": "segunda-feira",
                    "terca": "terça-feira",
                    "quarta": "quarta-feira",
                    "quinta": "quinta-feira",
                    "sexta": "sexta-feira",
                    "sabado": "sábado",
                    "domingo": "domingo",
                }
                heading = f"As disciplinas ofertadas na {labels[day_name]} são:"

            lines = [heading, ""]
            for item in raw_data:
                name = item.get("nomeDisciplina")
                if not name:
                    continue
                workload = item.get("cargaHoraria")
                suffix = f" — carga horária: {workload} h" if workload else ""
                lines.append(f"- {name}{suffix}")
            return "\n".join(lines)

        if (
            "turma" in normalized
            and self._is_tads_course_question(normalized)
            and not any(
                term in normalized
                for term in ("aula", "horario", "dia", "disciplina", "sala")
            )
        ):
            names = []
            for item in raw_data:
                iri = item.get("turma", "").rsplit("#", 1)[-1]
                match = re.search(r"turma_TADS_([1-6])Periodo", iri)
                if match:
                    name = f"TADS {match.group(1)}º período"
                    if name not in names:
                        names.append(name)
            if not names:
                return "Não foram encontradas turmas cadastradas para o curso de TADS."
            lines = ["Turmas cadastradas para o curso de TADS:", ""]
            lines.extend(f"- {name}" for name in names)
            return "\n".join(lines)

        if (
            "periodo" in normalized
            and not any(
                term in normalized
                for term in (
                    "disciplina",
                    "turma",
                    "aula",
                    "horario",
                    "dia",
                    "professor",
                    "sala",
                    "turno",
                )
            )
        ):
            periods = []
            for item in raw_data:
                iri = item.get("periodo", "").rsplit("#", 1)[-1]
                match = re.search(r"periodo([1-6])", iri)
                if match:
                    label = f"{match.group(1)}º período"
                    if label not in periods:
                        periods.append(label)
            if not periods:
                return "Não foram encontrados períodos cadastrados no curso."
            lines = ["Períodos cadastrados no curso:", ""]
            lines.extend(f"- {period}" for period in periods)
            return "\n".join(lines)

        if (
            "dia" in normalized
            and not any(
                term in normalized
                for term in (
                    "aula",
                    "disciplina",
                    "professor",
                    "horario",
                    "turma",
                    "sala",
                    "turno",
                )
            )
        ):
            days = []
            for item in raw_data:
                name = item.get("diaSemana")
                if name and name not in days:
                    days.append(name)
            if not days:
                return "Não foram encontrados dias cadastrados na ontologia."
            lines = ["Dias da semana cadastrados:", ""]
            lines.extend(f"- {day}" for day in days)
            return "\n".join(lines)

        if (
            "horario" in normalized
            and not any(
                term in normalized
                for term in (
                    "aula",
                    "disciplina",
                    "professor",
                    "dia",
                    "turma",
                    "sala",
                    "turno",
                )
            )
        ):
            intervals = []
            for item in raw_data:
                start = item.get("horaInicio")
                end = item.get("horaFim")
                interval = f"{start}–{end}" if start and end else None
                if interval and interval not in intervals:
                    intervals.append(interval)
            if not intervals:
                return "Não foram encontrados horários cadastrados na ontologia."
            lines = ["Horários cadastrados:", ""]
            lines.extend(f"- {interval}" for interval in intervals)
            return "\n".join(lines)

        if (
            "turno" in normalized
            and not any(
                term in normalized
                for term in (
                    "aula",
                    "disciplina",
                    "professor",
                    "dia",
                    "horario",
                    "turma",
                    "sala",
                )
            )
        ):
            shifts = []
            for item in raw_data:
                name = item.get("nomeTurno")
                if name and name not in shifts:
                    shifts.append(name)
            if not shifts:
                return "Não foram encontrados turnos cadastrados na ontologia."
            lines = ["Turnos cadastrados:", ""]
            lines.extend(f"- {shift}" for shift in shifts)
            return "\n".join(lines)

        if (
            "sala" in normalized
            and not any(
                term in normalized
                for term in (
                    "disciplina",
                    "turma",
                    "alocad",
                    "aula",
                    "horario",
                    "dia",
                    "turno",
                    "professor",
                )
            )
        ):
            rooms = []
            for item in raw_data:
                name = item.get("nomeSala")
                if name and name not in rooms:
                    rooms.append(name)
            if not rooms:
                return "Não foram encontradas salas cadastradas na ontologia."
            lines = ["Salas cadastradas:", ""]
            lines.extend(f"- {room}" for room in rooms)
            return "\n".join(lines)

        if (
            "disciplina" in normalized
            and "professor" not in normalized
            and not any(
                term in normalized
                for term in (
                    "aula",
                    "horario",
                    "dia",
                    "sala",
                    "turma",
                    "periodo",
                    "turno",
                )
            )
        ):
            disciplines = []
            for item in raw_data:
                name = item.get("nomeDisciplina")
                if name and name not in disciplines:
                    disciplines.append(name)
            if not disciplines:
                return "Não foram encontradas disciplinas cadastradas no curso de TADS."
            lines = ["Disciplinas cadastradas no curso de TADS:", ""]
            lines.extend(f"- {name}" for name in disciplines)
            return "\n".join(lines)

        prompt = build_response_prompt(user_question, raw_data)
        
        response = self.client.chat.completions.create(
            model=self.model_name,
            messages=[
                {
                    "role": "system",
                    "content": "Você é um assistente acadêmico amigável do IFG Câmpus Jataí."
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            temperature=0.0 # Resposta estritamente baseada nos dados da Triplestore
        )
        
        return response.choices[0].message.content.strip()

    def run(self, user_question: str, verbose: bool = True) -> dict:
        """
        Executa o fluxo completo do pipeline Text-to-SPARQL com tratamento de erros.
        """
        result_log = {
            "question": user_question,
            "sparql": None,
            "raw_data": [],
            "final_answer": None,
            "error": None
        }

        try:
            # 1. Tradução Text-to-SPARQL
            if verbose:
                print(f"\n[1] Pergunta recebida: '{user_question}'")
                print("-> Solicitando geração de SPARQL ao Qwen via Groq...")
                
            sparql_query = self.generate_sparql(user_question)
            result_log["sparql"] = sparql_query
            
            if verbose:
                print(f"\n[2] Consulta SPARQL Gerada:\n{sparql_query}")

            try:
                validate_sparql_query(sparql_query)
            except ValueError as error:
                result_log["error"] = str(error)
                result_log["final_answer"] = str(error)
                return result_log

            # 2. Execução na Triplestore Fuseki
            if verbose:
                print("\n-> Executando consulta no Apache Jena Fuseki...")
                
            fuseki_res = self.fuseki.execute_query(sparql_query)
            
            if not fuseki_res["success"]:
                result_log["error"] = fuseki_res["error"]
                if verbose:
                    print(f"\n[X] Erro no Fuseki: {fuseki_res['error']}")
                result_log["final_answer"] = "Desculpe, ocorreu uma falha ao interpretar a consulta na base semântica."
                return result_log

            # Limpa e formata os bindings RDF em um JSON legível
            clean_data = self.fuseki.format_bindings_to_clean_json(fuseki_res["data"])
            result_log["raw_data"] = clean_data
            
            if verbose:
                print(f"\n[3] Dados Retornados do Fuseki ({len(clean_data)} registro(s)):\n{json.dumps(clean_data, ensure_ascii=False, indent=2)}")

            if self._query_uses_aula_data(sparql_query):
                aula_count_result = self.fuseki.execute_query("""
PREFIX : <http://www.semanticweb.org/luan/ontologies/2026/8/untitled-ontology-6#>
SELECT (COUNT(DISTINCT ?aula) AS ?qtdAulas)
WHERE {
  ?aula a :Aula .
}
""")
                if not aula_count_result["success"]:
                    raise RuntimeError(
                        aula_count_result.get("error")
                        or "Não foi possível verificar se há dados de Aula no Fuseki."
                    )
                if not aula_count_result["data"]:
                    raise RuntimeError(
                        "A consulta de verificação não retornou a quantidade de aulas."
                    )
                aula_count = int(
                    aula_count_result["data"][0].get("qtdAulas", {}).get("value", "0")
                )
                if aula_count == 0:
                    result_log["final_answer"] = (
                        "Não foram encontradas instâncias de aulas na ontologia do Fuseki."
                    )
                    if verbose:
                        print(f"\n[4] Resposta Final do Agente:\n{result_log['final_answer']}\n")
                    return result_log

            # 3. Formatação da Resposta Final em Linguagem Natural
            if verbose:
                print("\n-> Formatando resposta em linguagem natural...")
                
            final_answer = self.generate_natural_response(user_question, clean_data)
            result_log["final_answer"] = final_answer
            
            if verbose:
                print(f"\n[4] Resposta Final do Agente:\n{final_answer}\n")
                
            return result_log

        except Exception as e:
            result_log["error"] = str(e)
            result_log["final_answer"] = "Ocorreu um erro interno durante o processamento do pipeline."
            if verbose:
                print(f"\n[X] Exceção no Pipeline: {str(e)}")
            return result_log

# Teste direto do módulo via terminal
if __name__ == "__main__":
    pipeline = LLMPipeline()
    
    # Pergunta de teste para validação da Fase 3
    pergunta_teste = "Quais disciplinas são ofertadas para a turma do 2° período?"
    pipeline.run(pergunta_teste)