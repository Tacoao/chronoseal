# Chronoseal

Chronoseal permet de déposer un message qui ne pourra être lu qu'à une date
choisie. Avant cette date, personne ne peut l'ouvrir, même avec un accès direct
à la base de données. Une fois la capsule ouverte, n'importe qui peut vérifier
que le message n'a pas changé depuis le dépôt.

Projet d'Ali Kafagy, en binôme avec Ahmed Kafagy, pour le projet Cloud 2026.
On s'en sert aussi pour faire les TP de DevOps.

## L'idée

Si c'est l'API qui vérifie la date, il suffit de lire la base pour tricher. On a
donc séparé le travail en deux services. `capsule-service` reçoit les requêtes
et stocke les capsules, mais n'a jamais la clé. `seal-service` a la clé et
refuse de déchiffrer avant l'heure.

La date d'ouverture est liée au chiffré. Si quelqu'un la modifie en base, la
capsule ne s'ouvre pas plus tôt, elle devient illisible.

Quelques usages : une lettre à soi-même dans cinq ans, des pronostics entre
amis, un sujet d'examen sous embargo, des offres remises sous pli scellé.

## Architecture

```mermaid
flowchart LR
  C[Navigateur ou client REST] -->|HTTPS| G[Gateway Istio]
  G -->|/api/capsules et front| CS[capsule-service<br/>Java 17 · Spring Boot]
  CS -->|gRPC, mTLS| SS[seal-service<br/>Python 3.12]
  CS -->|mTLS| DB[(PostgreSQL 17<br/>volume persistant)]
  K[[Secret Kubernetes<br/>clé maîtresse]] -.-> SS
```

| Service | Techno | Port | Rôle |
|---|---|---:|---|
| `capsule-service` | Java 17, Spring Boot 3.5, JPA, Flyway | 8080 (REST) | API publique, front, validation, stockage du chiffré |
| `seal-service` | Python 3.12, grpcio, cryptography | 50051 (gRPC) | chiffrement AES-256-GCM et contrôle de la date |
| `postgres` | PostgreSQL 17 | 5432 | capsules (métadonnées et chiffrés), jamais de message en clair |

La crypto, le modèle de menace et nos choix sont expliqués dans
[docs/architecture.md](docs/architecture.md).

## API

| Méthode | Chemin | Réponse |
|---|---|---|
| `POST` | `/api/capsules` | 201, avec l'empreinte SHA-256 du message |
| `GET` | `/api/capsules` | les métadonnées de toutes les capsules, sans contenu |
| `GET` | `/api/capsules/{id}` | les métadonnées d'une capsule |
| `GET` | `/api/capsules/{id}/content` | 423 avant la date, puis le message et le sel |
| `GET` | `/` | le front : déposer, suivre le compte à rebours, ouvrir et vérifier l'empreinte |

```bash
curl -s -X POST http://localhost:8080/api/capsules \
  -H 'Content-Type: application/json' \
  -d '{"title": "Pronostic", "author": "ali", "message": "La France gagne 2-1", "unlockAt": "2030-07-19T21:00:00Z"}'
```

À l'ouverture, `SHA-256(sel || message)` doit redonner l'empreinte reçue au
dépôt. Le front fait ce calcul dans le navigateur. Les erreurs sont au format
`application/problem+json`.

## Lancer le projet

Il faut Docker, un JDK 17 et Python 3.12.

> Clonez le dépôt dans un dossier dont le chemin ne contient pas de `:`. Java
> s'en sert comme séparateur et Gradle ne marche plus.

```bash
python3 scripts/project.py prerequisites
```

Pour lancer les deux services et rejouer les tests d'intégration :

```bash
python3 scripts/project.py compose-up
python3 scripts/project.py integration
python3 scripts/project.py compose-down
```

`compose-test` enchaîne tout : démarrage, scénario nominal, arrêt de
seal-service, scénario dégradé (503 attendu) puis arrêt du graphe.

```bash
python3 scripts/project.py compose-test
```

Si le port 8080 est déjà pris, ajoutez `CAPSULE_HTTP_PORT=18080` devant les
commandes.

Pour rejouer en local les mêmes contrôles que la CI (tests, Checkstyle, Ruff et
versions épinglées) :

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r apps/seal-service/requirements-dev.txt
python scripts/project.py verify
```

Le déploiement sur Minikube avec Istio est décrit dans
[docs/deploiement.md](docs/deploiement.md). On l'a testé de bout en bout depuis
un clone propre, gateway et répartition gRPC comprises.

## Le dépôt

```text
apps/capsule-service/   API REST en Java
apps/seal-service/      service gRPC en Python
proto/                  contrat gRPC commun aux deux services
k8s/base/               manifestes Kustomize et gateway Istio
k8s/overlays/minikube/  variante locale avec des images construites dans Minikube
scripts/project.py      commandes locales, les mêmes que dans la CI
tests/integration/      tests boîte noire de l'API, contre les conteneurs
docs/                   architecture, déploiement et comptes rendus de TP
.github/                workflows et Dependabot
```

## Avancement

On suit le barème du sujet Cloud. Chaque TP DevOps a sa propre branche, fusionnée
ensuite dans `main`.

| Étape | Contenu | État |
|---|---|---|
| Cloud 10/20 | service REST, image Docker sur GHCR et Docker Hub, Deployment et Service | fait |
| Cloud 12/20 | gateway Istio | fait |
| Cloud 14/20 | deuxième service relié en gRPC, Docker Compose | fait |
| Cloud 16/20 | PostgreSQL en StatefulSet avec volume, migrations Flyway, deux répliques de capsule-service | fait |
| Cloud 18/20 | mTLS strict, AuthorizationPolicy, RBAC, HTTPS sur la gateway | fait |
| Cloud 20/20 | images par digest et signature vérifiée (Kyverno), images amd64 et arm64, overlay `cloud` prêt | fait, déploiement dans un cloud à faire avec notre compte |
| Option | front servi par capsule-service | fait |
| TP01 DevOps | CI observable et bloquante ([compte rendu](docs/tp/TP01.md)) | fait, tag `checkpoint/01-ci` |
| TP02 DevOps | preuves des images ([compte rendu](docs/tp/TP02.md)) | fait, tag `checkpoint/02-supply-chain` |
| TP03 DevOps | communication entre services ([compte rendu](docs/tp/TP03.md)) | fait |

La sécurité du cluster est détaillée dans
[docs/architecture.md](docs/architecture.md#sécurité-du-cluster), et chaque
vérification se rejoue avec les commandes de
[docs/deploiement.md](docs/deploiement.md#vérifier-la-sécurité-du-cluster).

## CI

| Workflow | Jobs |
|---|---|
| `CI - capsule-service` | Java tests, Java quality, Java Docker image, Java supply chain |
| `CI - seal-service` | Python tests, Python quality, Python Docker image, Python supply chain |
| `CI - repository security` | Secret detection, Supply-chain policy |
| `CI - dependency review` | Dependency review (sur les PR) |
| `CI - inter-service integration` | Inter-service integration (Compose, nominal puis dégradé) |

Les images sont publiées sur GHCR uniquement depuis `main`. Elles sont ensuite
signées avec Cosign, accompagnées d'un SBOM et d'une attestation de provenance,
puis scannées par Trivy sur leur digest.

## Commits

Chaque commit commence par l'étape qu'il traite : `[Cloud 14/20]` pour le barème
du projet, `[TP01 §2]` pour une section d'un TP.
