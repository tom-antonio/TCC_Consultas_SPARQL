import os
from dotenv import load_dotenv

# Carrega variáveis de ambiente de um arquivo .env (se existir)
load_dotenv()

# URLs do dataset e do endpoint somente de consulta do Fuseki.
FUSEKI_DATASET_URL = os.getenv(
    "FUSEKI_DATASET_URL",
    "http://localhost:3030/TADS_2026_2",
)
FUSEKI_QUERY_URL = os.getenv(
    "FUSEKI_QUERY_URL",
    f"{FUSEKI_DATASET_URL.rstrip('/')}/query",
).rstrip("/")
if not FUSEKI_QUERY_URL.endswith("/query"):
    raise RuntimeError(
        "FUSEKI_QUERY_URL deve apontar para o endpoint /query do Fuseki."
    )
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
FUSEKI_USER = os.getenv("FUSEKI_USER", "admin")
FUSEKI_ADMIN_PASSWORD = os.getenv("FUSEKI_ADMIN_PASSWORD")
ONTOLOGY_FILE = os.getenv(
    "ONTOLOGY_FILE",
    os.path.join(
        os.path.dirname(__file__),
        "data",
        "Onto_Label_TADS.rdf",
    ),
)

# Chave de API da LLM (OpenAI, Groq, etc.)
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
if not GROQ_API_KEY:
    raise RuntimeError(
        "A variável de ambiente GROQ_API_KEY não foi definida. "
        "Configure-a no arquivo .env."
    )

# Prefixo padrão da ontologia
ONTOLOGY_PREFIX = """
PREFIX : <http://www.semanticweb.org/luan/ontologies/2026/8/untitled-ontology-6#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""
