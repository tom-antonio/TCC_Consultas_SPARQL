import argparse
import json
import os
from urllib.request import Request, urlopen

from bert_score import score


API_URL = os.getenv("BACKEND_CHAT_URL", "http://localhost:8000/api/chat")
MODEL_TYPE = "xlm-roberta-large"

CASES = [
    {
        "id": "CQ1",
        "question": "Quais disciplinas são ofertadas para a turma do 6º período?",
        "reference": (
            "No 6º período são ofertadas Empreendedorismo (54 h), Legislação de "
            "Informática (54 h), Programação III (54 h), Programação para Web III "
            "(54 h), Sistemas Operacionais (54 h) e Trabalho de Conclusão de Curso "
            "II (108 h)."
        ),
    },
    {
        "id": "CQ2",
        "question": (
            "Quais são os horários e dias da semana das aulas ministradas pelo professor Leizer?"
        ),
        "reference": (
            "Leizer Fernandes Moraes ministra Engenharia de Software I às "
            "sextas-feiras, das 19:00 às 20:30 e das 20:45 às 22:15."
        ),
    },
    {
        "id": "CQ3",
        "question": "Quais salas pertencentes exclusivamente ao curso de TADS?",
        "reference": (
            "A ontologia associa ao curso TADS as salas Laboratório TADS 01, "
            "Laboratório TADS 02, Laboratório TADS 03 e Laboratório de Redes. "
            "A consulta fornecida não verifica se essas salas também pertencem "
            "a outros cursos e, portanto, não prova exclusividade."
        ),
    },
    {
        "id": "CQ4",
        "question": (
            "Quais disciplinas e turmas estão alocadas no TADS2 (Laboratório TADS 02)?"
        ),
        "reference": (
            "No Laboratório TADS 02 estão Algoritmos II, da turma TADS do 2º "
            "período, e Empreendedorismo, Legislação de Informática, Programação "
            "III e Programação para Web III, da turma TADS do 6º período."
        ),
    },
    {
        "id": "CQ5",
        "question": (
            "Quais salas de aula estão livres (sem aulas alocadas) na quarta-feira "
            "no período noturno?"
        ),
        "reference": (
            "Nenhuma sala de aula do TADS está livre na quarta-feira à noite. "
            "Laboratório TADS 01, Laboratório TADS 02, Laboratório TADS 03 e "
            "Laboratório de Redes têm aulas alocadas nos dois blocos noturnos, "
            "das 19:00 às 20:30 e das 20:45 às 22:15."
        ),
        "gold_sparql": """PREFIX : <http://www.semanticweb.org/luan/ontologies/2026/8/untitled-ontology-6#>
SELECT DISTINCT ?nomeSala
WHERE {
  :cursoTADS :possuiSala ?sala .
  ?sala :nomeSala ?nomeSala .
  FILTER NOT EXISTS {
    ?aula a :Aula ;
          :ministraEm ?sala ;
          :ocorreNoDia :diaQua ;
          :ocorreEmHorario ?horario .
    VALUES ?horario { :HorarioBlocoNoiteI :HorarioBlocoNoiteII }
  }
}
ORDER BY ?nomeSala
""",
    },
    {
        "id": "CQ6",
        "question": "Quais disciplinas ocorrem aos sábados no período vespertino?",
        "reference": (
            "Projeto Interdisciplinar II e Projeto Interdisciplinar IV ocorrem "
            "aos sábados no período vespertino."
        ),
    },
    {
        "id": "CQ7",
        "question": (
            "Quais disciplinas possuem carga horária de 81h e em quais dias "
            "elas são ministradas?"
        ),
        "reference": (
            "Análise de Sistemas ocorre às segundas e terças-feiras. Programação I "
            "ocorre às terças e quartas-feiras. Projeto Interdisciplinar II e "
            "Projeto Interdisciplinar IV ocorrem aos sábados. Banco de Dados II, "
            "Estruturas de Dados, Projeto Interdisciplinar I e Projeto "
            "Interdisciplinar III têm carga horária de 81 horas, mas não há dia "
            "associado a uma instância de aula para essas disciplinas na ontologia."
        ),
    },
    {
        "id": "CQ8",
        "question": (
            "Algum professor está inscrito em mais de uma disciplina no mesmo dia e horário?"
        ),
        "reference": (
            "Não foram encontrados professores associados a mais de uma "
            "disciplina no mesmo dia e horário."
        ),
    },
    {
        "id": "CQ9",
        "question": "Qual a turma que está inscrita na disciplina de Banco de Dados?",
        "reference": (
            "Banco de Dados I é ofertada para a turma TADS do 2º período e "
            "Banco de Dados II para a turma TADS do 3º período."
        ),
    },
    {
        "id": "CQ10",
        "question": (
            "Quais disciplinas são ministradas às 19h até 20:30h na quinta-feira?"
        ),
        "reference": (
            "Na quinta-feira, das 19:00 às 20:30, são ministradas Administração "
            "de Serviços na Internet por Cleuber Antônio Teixeira Cardoso no "
            "Laboratório TADS 01; Banco de Dados I por Sergio Henrique de "
            "Almeida no Laboratório TADS 03; Interação Humano-computador por "
            "Danillo Vaz Borges de Assis no Laboratório de Redes; e Programação "
            "para Web III por Murilo de Assis Silva no Laboratório TADS 02."
        ),
    },
]


def fetch_answer(question: str) -> str:
    body = json.dumps({"question": question}, ensure_ascii=False).encode("utf-8")
    request = Request(
        API_URL,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urlopen(request, timeout=120) as response:
        result = json.loads(response.read().decode("utf-8"))

    answer = result.get("response")
    if not isinstance(answer, str) or not answer.strip():
        raise RuntimeError(f"The API returned no answer for {question!r}.")
    return answer


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cq", choices=[case["id"] for case in CASES])
    args = parser.parse_args()
    cases = [case for case in CASES if args.cq is None or case["id"] == args.cq]
    predictions = [fetch_answer(case["question"]) for case in cases]
    references = [case["reference"] for case in cases]
    precision, recall, f1 = score(
        cands=predictions,
        refs=references,
        model_type=MODEL_TYPE,
        batch_size=4,
        verbose=True,
    )

    for case, p_score, r_score, f_score in zip(
        cases,
        precision.tolist(),
        recall.tolist(),
        f1.tolist(),
    ):
        print(
            f"{case['id']}: P={p_score:.4f} "
            f"R={r_score:.4f} F1={f_score:.4f}"
        )
    if args.cq:
        case = cases[0]
        print(f"System answer: {predictions[0]}")
        print(f"Reference: {case['reference']}")
        if "gold_sparql" in case:
            print(f"Gold SPARQL:\n{case['gold_sparql']}")
    print(f"Macro BERTScore F1: {f1.mean().item():.4f}")


if __name__ == "__main__":
    main()