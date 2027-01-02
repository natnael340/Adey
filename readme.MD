# 🚀 Adey – AI-Powered Chatbot for Customer Support and Sales

Adey is an AI-powered chatbot designed to enhance customer support and sales for businesses. It leverages Retrieval-Augmented Generation (RAG) to fetch answers from company documents, improving response accuracy and user experience.

## 🌟 Key Features

- 🔐 Authentication & Authorization – Secure user access.
- 📊 Rate Limiting – Controls incoming traffic to ensure service stability.
- 📦 Containerization – Utilized for scalable deployment.
- 📜 Logging – Implements logging mechanisms for monitoring and analysis.
- ⚡ Caching – Enhances performance through efficient caching strategies.

## ⚙️ Getting Started

### 🛠️ Prerequisites

Ensure you have the following installed:

- 🐳 Docker
- 🏗️ Docker Compose

### 🚀 Installation & Setup

1️⃣ **Clone the repository**:

```
git clone https://github.com/natnael340/Adey.git
cd Adey
```

2️⃣ **Build the Docker containers**:

```
docker compose -f docker-compose.dev.yml build
```

3️⃣ **Start the application**:

```
docker compose -f docker-compose.dev.yml up
```

For production, use `docker-compose.prod.yml` instead.

## 💬 How a message becomes an answer

1. The widget (`widget/src/api.ts`) loads its settings and history from `GET /api/v1/rag/chat_bot/<id>/`, then opens the websocket `/rag/<id>/messages/`.
2. `ChatConsumer` (`adey_apps/rag/consumers.py`) checks the website and session, and receives the message.
3. `receive_question` (`limits.py`) saves it, shows it in the owner's inbox, and decides if the assistant may answer (monthly limit, human takeover).
4. `answer` (`passes.py`) loads recent history and runs `RouterPass` (`router.py`).
5. The router picks documents (`rag_pass.py`), skills (`tool_pass.py`), small talk (`conversation_pass.py`) or a person (`person_request.py`).
6. The consumer saves the reply and sends it back, through `delivery.py` when the message has a client ID. Widgets before 1.1.0 send none.
7. After a takeover the owner replies from Messages: `HumanHandOffViewSet` (`views.py`) posts through `handoff.py` to the same websocket.

## 📄 How a document goes live

1. An upload or a change saves the document as `waiting` and wakes `knowledge_worker` (`wake_builder` in `adey_apps/rag/knowledge.py`).
2. The worker claims the oldest waiting document, embeds only new text, then swaps old and new passages in one step (`index_document` in `ingest.py`). Until then the old version answers.
3. A document that looks internal stops in `review` until its owner decides. A file that can't be used becomes `failed` with a reason.
4. The worker also looks for waiting documents every minute, so an upload made while the broker was down is not lost. A build without a sign of life for 90 seconds starts again where it stopped. An error is tried again after about 2 and 32 minutes. After 3 tries the document is `failed`.

## 🚢 Deployment

Every push to `main` runs the CI tests, builds an image (`ghcr.io/natnael340/adey:<commit-sha>`) and deploys it to EC2 with a blue/green switch (`devops/scripts/deploy.sh`):

1. run migrations once
2. start the idle backend color (`backend_blue` / `backend_green`) with the new image
3. wait for `/health` to pass. If it doesn't, the deploy stops and the live color keeps serving
4. point nginx at the new color (`devops/nginx/upstream/active.conf`) and reload it gracefully
5. restart `knowledge_worker`, which builds documents
6. after a short drain, stop the old color and restart the celery worker

PRs and pushes to `develop` only run checks: missing migrations, `migrate`, and `pytest`.

Pushes to `main` also run `answer-quality` before the deploy, but only when something the answers depend on (bot code, test cases, `settings.py`, packages, the workflow) differs from the last version that passed. Models set in the server's `.production.env` are not seen by it. It builds the five test bots in `adey_apps/rag/evals/`, asks the `printavenue` and `adey` bots every case and shows the numbers in the job summary. At least 95% of the questions a bot can't answer must be refused. Another bot checks that internal content never reaches a customer. `eval_search` checks search alone on the other three, the same shop in English, Polish and Amharic: in each language the right passage must be among the first 5 results for at least 90% of the questions, and no language may be more than 5 points behind the best one. A miss or a leak stops the release; the `continue-on-error` line in `.github/workflows/ci-cd.yml` is the switch. The job needs the repository secrets `OPENAI_API_KEY` and `TYPESAFE_API_KEY`.

To run it yourself: `python manage.py create_eval_bots <your-user-email>`, then the `eval_rag` commands it prints, or `python manage.py eval_search` for search. Each run adds its numbers to `adey_apps/rag/evals/results.jsonl`. Runs on the `eval-…` bots can't be compared with the older `customer-support` and `adey-customer-support` lines, which used hand-made bots.

**After the first deploy with English translations for Amharic search**, run `python manage.py reindex_chats` if any bot has Amharic documents. Do it only when the old backend and worker have stopped: a build by the old code stores no translations.

**Rollback:** re-run the `deploy` job of an older successful run in GitHub Actions, or run `./devops/scripts/deploy.sh <old-sha>` on the server.

The production compose file no longer includes an in-compose `db` service. Configure an external database before deploying, with `DATABASE_URL` and `PG_VECTOR_DB_URL` set in `.production.env`.


## 🤝 Contributing

Contributions are welcome! Feel free to open an issue or submit a pull request.
