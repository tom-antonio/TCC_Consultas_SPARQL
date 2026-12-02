import base64
import logging
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


logger = logging.getLogger(__name__)


def load_ontology(
    ontology_path: str,
    dataset_url: str,
    username: str,
    password: str | None,
    retry_attempts: int = 30,
    retry_delay_seconds: float = 2,
) -> None:
    """Replace the Fuseki default graph with the configured RDF file."""
    rdf_content = Path(ontology_path).read_bytes()
    request_url = f"{dataset_url.rstrip('/')}/data?default"
    authorization = None
    if password:
        credentials = base64.b64encode(
            f"{username}:{password}".encode("utf-8")
        ).decode("ascii")
        authorization = f"Basic {credentials}"

    for attempt in range(1, retry_attempts + 1):
        request = Request(
            request_url,
            data=rdf_content,
            headers={"Content-Type": "application/rdf+xml"},
            method="PUT",
        )
        if authorization:
            request.add_header("Authorization", authorization)

        try:
            with urlopen(request, timeout=30):
                logger.info("Ontologia carregada no Fuseki a partir de %s", ontology_path)
            return
        except HTTPError as error:
            if (
                error.code < 500
                and error.code != 404
            ) or attempt == retry_attempts:
                raise RuntimeError(
                    f"Fuseki rejeitou a carga da ontologia (HTTP {error.code})."
                ) from error
        except URLError as error:
            if attempt == retry_attempts:
                raise RuntimeError(
                    f"Não foi possível carregar a ontologia no Fuseki: {error.reason}"
                ) from error

        time.sleep(retry_delay_seconds)

    raise RuntimeError("Não foi possível carregar a ontologia no Fuseki.")
