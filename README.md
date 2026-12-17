# Consultas SPARQL para TADS

Este projeto oferece uma interface conversacional para consultar informações acadêmicas do curso de TADS armazenadas em uma ontologia RDF/OWL. A aplicação é composta por três serviços, executados em containers Docker:

- **AnythingLLM:** interface de chat. Está configurado para encaminhar as mensagens ao back-end usando uma API compatível com OpenAI.
- **Back-end Python:** aplicação FastAPI que recebe as perguntas e coordena a geração, execução e apresentação das consultas.
- **Apache Jena Fuseki:** repositório semântico que armazena a ontologia e disponibiliza o endpoint SPARQL.

## Como funciona

1. O usuário envia uma pergunta pela interface do AnythingLLM.
2. O backend verifica se a pergunta corresponde a um tipo de consulta recorrente. Nesses casos, pode montar a consulta SPARQL por regras determinísticas; nos demais, solicita sua geração ao modelo configurado na Groq API, usando instruções baseadas no esquema da ontologia.
3. O backend envia a consulta ao Fuseki e organiza os dados retornados.
4. Os resultados são transformados em uma resposta em linguagem natural e enviados de volta à interface.

Ao iniciar, o backend carrega no Fuseki o arquivo RDF configurado. No Docker Compose, o caminho definido é `backend/data/Onto_Label_TADS.rdf`.
As consultas usam o endpoint `/query`, sem credenciais administrativas, e aceitam apenas SPARQL `SELECT` ou `ASK`. A senha de administrador do Fuseki continua sendo usada pelo backend somente para carregar a ontologia na inicialização.

## Acesso em produção

A interface publicada está disponível em [https://tadsjatai.tech](https://tadsjatai.tech).

O arquivo [deploy/nginx/tadsjatai.tech.conf.example](deploy/nginx/tadsjatai.tech.conf.example) reproduz o bloco Nginx informado para encaminhar `/` ao AnythingLLM na porta `3001` e `/sparql-api/` ao backend na porta `8000`. Ele pressupõe que o Nginx e os containers estejam no mesmo servidor. O bloco fornecido escuta na porta `80` e não configura TLS; como o endereço público usa HTTPS, a terminação TLS deve estar configurada em outro bloco ou em um proxy externo. Não inclua chaves privadas, tokens ou arquivos `.env` no repositório.

## Como executar

### Pré-requisitos

- Docker Desktop em execução, com Docker Compose habilitado;
- chave de API da Groq.

### Inicialização

1. Na raiz do projeto, crie o arquivo `.env` a partir do exemplo:

   ```powershell
   Copy-Item .env.example .env
   ```

2. Edite `.env` e substitua os valores de exemplo. Informe sua chave em `GROQ_API_KEY` e defina valores próprios para `FUSEKI_ADMIN_PASSWORD` e `ANYTHINGLLM_JWT_SECRET`. Não compartilhe nem versione o arquivo `.env`.
3. Construa as imagens e inicie os serviços:

   ```powershell
   docker compose up --build -d
   ```

4. Acesse os serviços:
   - AnythingLLM: [http://localhost:3001](http://localhost:3001)
   - Documentação interativa da API: [http://localhost:8000/docs](http://localhost:8000/docs)
   - Apache Jena Fuseki: [http://localhost:3030](http://localhost:3030)

## Comandos úteis

Consultar o estado dos containers:

```powershell
docker compose ps
```

Acompanhar os logs do back-end:

```powershell
docker compose logs -f backend
```

Parar os serviços:

```powershell
docker compose down
```

O Compose usa volumes para os dados do Fuseki e do AnythingLLM. O comando `docker compose down` mantém esses volumes; evite `docker compose down -v` se quiser preservar os dados armazenados.
