# Architecture et sécurité

## Composants

```mermaid
flowchart LR
  C[Client HTTP] -->|REST /api/capsules| G[Istio ingress gateway]
  G --> CS[capsule-service<br/>Java 17 · Spring Boot]
  CS -->|gRPC chronoseal.seal.v1| SS[seal-service<br/>Python 3.12 · grpcio]
  CS --> DB[(PostgreSQL<br/>StatefulSet et volume)]
  K[[Secret seal-master-key]] -.-> SS
```

Tout le trafic entre ces pods passe en mTLS, et chaque flèche est la seule
autorisée vers sa cible (voir [Sécurité du cluster](#sécurité-du-cluster)).

| Composant | Ce qu'il fait | Ce qu'il ne fait pas |
|---|---|---|
| Gateway Istio | seul point d'entrée, route `/api/capsules` | n'expose ni Actuator ni seal-service |
| `capsule-service` | API REST, front, validation, stockage | n'a jamais la clé et ne stocke jamais le message en clair |
| `seal-service` | chiffre, déchiffre, vérifie la date | ne stocke rien, donc on peut le répliquer |
| PostgreSQL | métadonnées et chiffrés, schéma géré par Flyway | ne voit jamais un message en clair |
| Secret Kubernetes | clé maîtresse (32 octets), compte de la base | n'est jamais versionné, aucun rôle RBAC ne le lit |

## Dépôt et ouverture d'une capsule

```mermaid
sequenceDiagram
  participant U as Client
  participant C as capsule-service
  participant S as seal-service
  participant D as Base
  U->>C: POST /api/capsules {title, message, unlockAt}
  C->>C: valide (date future, moins de 100 ans)
  C->>S: Seal(capsule_id, message, unlock_at)
  S-->>C: {key_id, nonce, ciphertext}, commitment
  C->>D: INSERT (métadonnées et chiffré, sans le message)
  C-->>U: 201 Created {id, unlockAt, commitment}

  U->>C: GET /api/capsules/{id}/content
  alt avant la date (horloge de capsule-service)
    C-->>U: 423 Locked {unlockAt, secondsRemaining}
  else après la date
    C->>S: Unseal(capsule_id, unlock_at, payload)
    S->>S: refuse si now < unlock_at, vérifie le tag GCM
    S-->>C: plaintext, salt
    C-->>U: 200 {message, commitment, salt}
  end
```

## La crypto

Chaque capsule a sa propre clé, dérivée de la clé maîtresse avec HKDF-SHA256
(info `chronoseal/seal/v1/<id>`). Deux capsules n'ont donc jamais la même clé.
Le message est chiffré en AES-256-GCM avec un nonce aléatoire de 96 bits.

L'identifiant et la date d'ouverture (`"<id>|<date en secondes>"`) sont passés
en données associées. Ils ne sont pas chiffrés, mais ils sont authentifiés : si
l'un des deux change, le déchiffrement échoue.

Au dépôt, seal-service renvoie aussi une empreinte, `SHA-256(sel || message)`,
avec un sel aléatoire de 16 octets scellé avec le message. Après l'ouverture, on
recalcule l'empreinte pour vérifier que le message n'a pas changé. Le sel évite
qu'on devine un message court (« oui », « non », un score) en essayant toutes
les possibilités.

## Ce qu'on protège, et contre qui

| Attaquant | Ce qu'il essaie | Ce qui se passe |
|---|---|---|
| Quelqu'un qui lit la base | lire les messages | impossible, seul le chiffré est stocké |
| Admin de la base | avancer `unlock_at` pour ouvrir plus tôt | `DATA_LOSS`, la date est authentifiée |
| Admin de la base | copier le chiffré d'une capsule ouverte dans une autre | échec, la clé et les données associées dépendent de l'id |
| `capsule-service` compromis | appeler `Unseal` avant la date | `FAILED_PRECONDITION`, seal-service suit sa propre horloge |
| Écoute du réseau du cluster | lire les échanges gRPC ou SQL | mTLS strict d'Istio, le clair est refusé |
| Autre pod du cluster, même dans le namespace | appeler `Unseal` ou la base directement | `403`, seul le ServiceAccount de capsule-service est autorisé |
| Compte Kubernetes de développeur ou de CI | lire le Secret de la clé | aucun de nos rôles RBAC ne donne accès aux Secret |
| Image remplacée dans le registre | déployer du code piégé | déploiement par digest, signature Cosign vérifiée par Kyverno |
| Accès à la clé maîtresse | tout déchiffrer | la crypto ne peut rien, d'où l'isolement de seal-service décrit plus haut |

Aucun schéma ne tient si la clé maîtresse fuite. On a donc concentré ce risque
dans un seul petit service sans état, plus facile à isoler que le reste.

## Le contrat gRPC

`proto/chronoseal/seal/v1/seal.proto` est la seule définition de l'interface.
Java et Python génèrent leur code à partir de ce fichier à chaque build, et le
code généré n'est pas versionné.

| Code gRPC | Cas | Réponse REST |
|---|---|---|
| `INVALID_ARGUMENT` | id, contenu ou date invalide | 502 (la validation REST aurait dû l'arrêter avant) |
| `FAILED_PRECONDITION` | date pas encore atteinte | 423 Locked |
| `DATA_LOSS` | chiffré, id ou date modifiés | 500 |
| `NOT_FOUND` | clé maîtresse inconnue | 500 |
| `UNAVAILABLE`, `DEADLINE_EXCEEDED` | service injoignable ou trop lent (3 s) | 503 |

## Pourquoi ces choix

REST à l'extérieur et gRPC à l'intérieur. L'API publique doit rester simple à
appeler, avec curl, un navigateur ou un futur front. Entre les services, gRPC
apporte un contrat typé et versionné, des codes d'erreur précis, un délai par
appel et une sonde de santé que Kubernetes sait interroger.

Deux langages, parce que chaque service prend ce qui lui va le mieux : Spring
Boot pour l'API et la persistance, la bibliothèque `cryptography` de Python pour
le chiffrement. C'est aussi la structure du dépôt de TP, avec un service Java et
un service Python.

Le contrat reste à la racine du dépôt et les images le reçoivent avec
`--build-context proto=proto`. Pas besoin d'en garder une copie par service.

## Sécurité du cluster

Chaque couche ferme une porte différente, et les manifestes sont dans
`k8s/base/security/` et `k8s/policies/`.

| Couche | Ce qu'elle fait | Fichier |
|---|---|---|
| mTLS strict | chiffre et authentifie tout le trafic entre pods, refuse le clair | `peer-authentication.yaml` |
| AuthorizationPolicy | tout est refusé, sauf gateway vers capsule-service, capsule-service vers seal-service et vers PostgreSQL | `authorization-policies.yaml` |
| RBAC | les services n'ont aucun droit sur l'API Kubernetes, les rôles humains et CI ne lisent pas les Secret | `rbac.yaml` |
| HTTPS | la gateway ne sert qu'en TLS, le port 80 redirige | `gateway/gateway.yaml` |
| Conteneurs | non-root, système de fichiers en lecture seule, aucune capability, seccomp | chaque Deployment et le StatefulSet |
| Images | déployées par digest, signature Cosign vérifiée à l'admission | `overlays/cloud`, `k8s/policies/verify-images.yaml` |

Pour le registre Docker Hub, les réglages se font sur le compte et pas dans le
dépôt : double authentification activée, et un jeton d'accès limité en lecture
et écriture à nos deux dépôts à la place du mot de passe pour `docker login`.

## Limites connues

PostgreSQL tourne en une seule instance. Une panne du nœud rend l'API
indisponible le temps que le pod revienne sur son volume. Une vraie haute
disponibilité demanderait un opérateur comme CloudNativePG, ou une base managée
dans le cloud.

On n'a pas activé Pod Security Admission en mode `restricted` : le conteneur
`istio-init` injecté par Istio a besoin de `NET_ADMIN`. Il faudrait passer au
plugin CNI d'Istio. On n'a pas non plus de NetworkPolicy, le CNI par défaut de
Minikube ne les applique pas. Les AuthorizationPolicy couvrent ce besoin, avec
en plus l'identité de l'appelant.

Pour la rotation de clé, `key_id` est déjà prévu dans le format. Mais re-sceller
une capsule encore fermée demandera une opération interne qui ne passe pas par
`Unseal`.

C'est l'horloge de seal-service qui décide. Si l'horloge d'un nœud dérive, les
capsules s'ouvrent trop tôt ou trop tard, il faut donc NTP sur les nœuds.
