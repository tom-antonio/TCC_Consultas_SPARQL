import json
from pyparsing import ParseBaseException
from rdflib.plugins.sparql.parser import parseQuery
from SPARQLWrapper import SPARQLWrapper, JSON, GET


def validate_sparql_query(query: str) -> None:
    if not query.strip():
        raise ValueError("A consulta SPARQL gerada está vazia.")

    try:
        parsed_query = parseQuery(query)
    except ParseBaseException as error:
        raise ValueError(
            "A consulta SPARQL gerada possui sintaxe inválida."
        ) from error

    if parsed_query[1].name not in ("SelectQuery", "AskQuery"):
        raise ValueError("Somente consultas SPARQL SELECT ou ASK podem ser executadas.")

class FusekiSparql:
    def __init__(
        self,
        endpoint_url: str = "http://localhost:3030/TADS_2026_2/query",
    ):
        """
        Inicializa a conexão com o endpoint SPARQL do Apache Jena Fuseki.
        O endpoint pode ser substituído pela variável FUSEKI_QUERY_URL.
        """
        self.endpoint_url = endpoint_url
        self.sparql = SPARQLWrapper(endpoint_url)

    def execute_query(self, query: str) -> dict:
        """
        Executa uma consulta SPARQL somente de leitura no Fuseki.
        """
        try:
            validate_sparql_query(query)
            self.sparql.setQuery(query)
            self.sparql.setReturnFormat(JSON)
            self.sparql.setMethod(GET)
            
            results = self.sparql.query().convert()
            if "results" in results and "bindings" in results["results"]:
                data = results["results"]["bindings"]
            elif isinstance(results.get("boolean"), bool):
                data = [
                    {
                        "boolean": {
                            "type": "literal",
                            "value": str(results["boolean"]).lower(),
                        }
                    }
                ]
            else:
                raise ValueError("O Fuseki retornou um formato SPARQL inesperado.")

            return {
                "success": True,
                "data": data,
                "error": None
            }
        except Exception as e:
            return {
                "success": False,
                "data": [],
                "error": f"Erro ao executar a consulta no Fuseki: {str(e)}"
            }

    def format_bindings_to_clean_json(self, bindings: list) -> list:
        """
        Limpa a resposta padrão do Fuseki/SPARQL, extraindo apenas os valores simplificados.
        """
        clean_results = []
        for row in bindings:
            clean_row = {}
            for var_name, var_data in row.items():
                # Extrai o valor do nó RDF (literal ou URI)
                clean_row[var_name] = var_data.get("value", "")
            clean_results.append(clean_row)
        return clean_results

# Exemplo rápido para teste manual do módulo (executar diretamente no terminal)
if __name__ == "__main__":
    client = FusekiSparql()
    
    # Consulta de teste para verificar se o Fuseki está ativo e a responder
    test_sparql = """
    PREFIX : <http://www.semanticweb.org/luan/ontologies/2026/8/untitled-ontology-6#>
    SELECT ?professor ?nomeProfessor WHERE {
        ?professor a :Professor ;
                   :nomeProfessor ?nomeProfessor .
    } LIMIT 5
    """
    
    print("Testando conexão com a Triplestore Fuseki...")
    response = client.execute_query(test_sparql)
    
    if response["success"]:
        data_limpa = client.format_bindings_to_clean_json(response["data"])
        print("Conexão estabelecida com sucesso!")
        print(json.dumps(data_limpa, indent=2, ensure_ascii=False))
    else:
        print(response["error"])