# Déploiement local sur Minikube

Il faut Docker, Minikube, kubectl (Kustomize est inclus), `istioctl` et
`openssl`. On a tout rejoué depuis un clone propre le 27 novembre 2026, sur un
Mac Apple Silicon avec Minikube 1.39, Kubernetes 1.37 et Istio 1.32.
PostgreSQL, la sécurité du cluster, le front et les images signées ont été
testés sur la même configuration les 26 et 27 décembre 2026, avec Kyverno 1.20.

```bash
minikube start --cpus=2 --memory=3500 --driver=docker
```

Par défaut, Docker Desktop donne à peine 4 Go à ses conteneurs, et Minikube
refuse de démarrer si on lui en demande davantage. 3,5 Go suffisent pour Istio,
Kyverno et nos cinq pods, prêts en 40 secondes environ. Si la machine fait autre
chose en même temps, les sondes peuvent expirer et relancer des pods. Dans ce
cas, ou si un pod reste en `Pending`, donnez plus de mémoire à Docker Desktop et
à Minikube, ou gardez une seule réplique de capsule-service :

```bash
kubectl -n chronoseal scale deployment/capsule-service --replicas=1
```

## Installer Istio

Le profil `demo` installe le plan de contrôle et l'ingress gateway.

```bash
istioctl install --set profile=demo -y
kubectl -n istio-system get pods
```

Le namespace `chronoseal` a le label `istio-injection: enabled`, donc chaque pod
reçoit un proxy Envoy. C'est pour ça qu'on voit `2/2` dans la colonne `READY`.

## Construire les images

L'overlay `minikube` utilise des images locales taguées `dev`. Depuis la
version 1.39, Minikube tourne avec containerd et non plus Docker, donc
`minikube docker-env` ne marche plus pour construire. On construit les images
sur la machine, puis on les charge dans le cluster. Le contrat gRPC est passé
avec `--build-context`.

```bash
docker build --build-context proto=proto -t chronoseal/capsule-service:dev apps/capsule-service
docker build --build-context proto=proto -t chronoseal/seal-service:dev apps/seal-service
minikube image load chronoseal/capsule-service:dev
minikube image load chronoseal/seal-service:dev
```

## Créer les secrets

Trois secrets sont créés à la main et ne sont jamais dans le dépôt. Le
namespace est créé à partir du dépôt, pour qu'il ait tout de suite le label
d'Istio.

```bash
kubectl apply -f k8s/base/namespace.yaml
```

La clé maîtresse de seal-service. Sans elle, seal-service ne démarre pas. Si
elle est perdue, toutes les capsules deviennent illisibles : en dehors d'un
test, il faut la sauvegarder.

```bash
kubectl -n chronoseal create secret generic seal-master-key \
  --from-literal=key-id=k1 \
  --from-literal=master-key="$(openssl rand -base64 32)"
```

Le compte PostgreSQL, lu par la base et par capsule-service :

```bash
kubectl -n chronoseal create secret generic postgres-credentials \
  --from-literal=username=chronoseal \
  --from-literal=password="$(openssl rand -base64 24)"
```

Le certificat HTTPS de la gateway. Il doit être dans `istio-system`, le
namespace de l'ingress gateway. En local, un certificat auto-signé suffit :

```bash
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout chronoseal.key -out chronoseal.crt \
  -subj "/CN=chronoseal.local" -addext "subjectAltName=DNS:chronoseal.local,DNS:localhost"
kubectl -n istio-system create secret tls chronoseal-tls --key chronoseal.key --cert chronoseal.crt
rm chronoseal.key
```

## Déployer

```bash
kubectl apply -k k8s/overlays/minikube
kubectl -n chronoseal get statefulsets,deployments,pods,services,pvc
```

| Ressource | Répliques | Exposition |
|---|---:|---|
| `capsule-service` | 2 (sans état, les capsules sont dans PostgreSQL) | gateway, `/api/capsules` et le front |
| `seal-service` | 2 (sans état) | interne, gRPC 50051, appelé seulement par capsule-service |
| `postgres` | 1 (StatefulSet, volume de 1 Gi) | interne, 5432, joignable seulement par capsule-service |

La base `k8s/base` pointe vers les tags `latest` de GHCR. Pour déployer les
images de la CI, on passe par l'overlay `cloud`, qui les fixe par digest (voir
plus bas).

## La base de données

Le schéma est créé par Flyway au démarrage de capsule-service, à partir de
`apps/capsule-service/src/main/resources/db/migration/`. Hibernate ne fait que
vérifier que les entités correspondent au schéma. Quand les deux répliques
démarrent en même temps, Flyway prend un verrou dans PostgreSQL et la migration
n'est jouée qu'une fois.

```bash
kubectl -n chronoseal exec postgres-0 -c postgres -- \
  sh -c 'psql -U "$POSTGRES_USER" -d chronoseal -c "select version, description, success from flyway_schema_history"'
```

Pour vérifier que les capsules survivent à la perte du pod de la base :

```bash
kubectl -n chronoseal delete pod postgres-0
kubectl -n chronoseal wait --for=condition=Ready pod/postgres-0 --timeout=120s
```

Le StatefulSet recrée `postgres-0` sur le même volume (`data-postgres-0`), et
`GET /api/capsules` renvoie toujours les mêmes capsules.

## Passer par la gateway

La Gateway Istio écoute en HTTPS sur le port 443 de l'ingress gateway, et le
port 80 ne fait que rediriger vers HTTPS. Le VirtualService ne route que
`/api/capsules` et le front (`/` et `/assets/`). Actuator et seal-service ne
sont pas joignables depuis l'extérieur.

```bash
kubectl -n istio-system port-forward deployment/istio-ingressgateway 31443:8443 31380:8080
```

Dans un autre terminal (`-k` parce que le certificat est auto-signé) :

```bash
curl -sk -X POST https://localhost:31443/api/capsules \
  -H 'Content-Type: application/json' \
  -d '{"title": "Test", "message": "Bonjour le futur", "unlockAt": "2030-01-01T00:00:00Z"}'
curl -sk https://localhost:31443/api/capsules
curl -sk -o /dev/null -w '%{http_code}\n' https://localhost:31443/actuator/health   # 404
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' http://localhost:31380/api/capsules   # 301 vers https
```

Le front est sur <https://localhost:31443/>. Le navigateur prévient que le
certificat n'est pas reconnu, c'est normal avec un certificat auto-signé.

## Vérifier la sécurité du cluster

### mTLS strict

La `PeerAuthentication` du namespace refuse tout échange en clair. Un pod sans
proxy Envoy, dans un autre namespace, ne peut donc plus parler à nos services :

```bash
kubectl create namespace mtls-test
kubectl -n mtls-test run probe --rm -it --restart=Never --image=curlimages/curl -- \
  curl -s -m 5 http://capsule-service.chronoseal:8080/api/capsules
kubectl delete namespace mtls-test
```

La connexion doit être coupée (`curl: (56) Recv failure: Connection reset by
peer`) au lieu de renvoyer la liste.

### Qui peut appeler qui

L'`AuthorizationPolicy` `deny-all` refuse tout par défaut dans le namespace.
Trois règles ouvrent ensuite un seul chemin chacune, en reconnaissant l'appelant
par l'identité mTLS de son ServiceAccount :

| Appelant | Cible | Autorisé |
|---|---|---|
| ingress gateway | capsule-service, `GET` et `POST`, hors `/actuator` | oui |
| capsule-service | seal-service, méthodes `chronoseal.seal.v1.SealService` | oui |
| capsule-service | postgres, port 5432 | oui |
| tout autre pod, même dans le namespace | n'importe quel service | non, `403` |

Pour le voir, on lance un pod qui reçoit un proxy Envoy dans le namespace, sous
le ServiceAccount `default`, et on essaie d'appeler seal-service et
capsule-service directement :

```bash
kubectl -n chronoseal run intrus --image=curlimages/curl --command -- sleep 3600
kubectl -n chronoseal wait --for=condition=Ready pod/intrus --timeout=60s
kubectl -n chronoseal exec intrus -c intrus -- curl -s -w ' %{http_code}\n' --http2-prior-knowledge \
  -X POST http://seal-service:50051/chronoseal.seal.v1.SealService/Unseal
kubectl -n chronoseal exec intrus -c intrus -- curl -s -w ' %{http_code}\n' http://capsule-service:8080/api/capsules
kubectl -n chronoseal delete pod intrus
```

Les deux appels doivent répondre `RBAC: access denied 403`. Sans les règles,
le même pod obtiendrait une réponse des services.

### RBAC

Les ServiceAccount des trois services n'ont aucun rôle et pas de jeton monté.
Pour les personnes et la CI, `k8s/base/security/rbac.yaml` définit deux rôles
qui n'ont jamais accès aux Secret :

```bash
kubectl auth can-i list pods -n chronoseal --as=system:serviceaccount:chronoseal:chronoseal-deployer             # yes
kubectl auth can-i patch deployments -n chronoseal --as=system:serviceaccount:chronoseal:chronoseal-deployer     # yes
kubectl auth can-i get secrets -n chronoseal --as=system:serviceaccount:chronoseal:chronoseal-deployer           # no
kubectl auth can-i create authorizationpolicies.security.istio.io -n chronoseal --as=system:serviceaccount:chronoseal:chronoseal-deployer   # no
kubectl auth can-i get pods -n chronoseal --as=ahmed --as-group=chronoseal-viewers                               # yes
kubectl auth can-i get secrets -n chronoseal --as=ahmed --as-group=chronoseal-viewers                            # no
kubectl auth can-i get pods -n chronoseal --as=system:serviceaccount:chronoseal:seal-service                     # no
```

## Déployer les images signées de la CI

L'overlay `cloud` déploie les images de GHCR par digest. Ce qui tourne est
exactement ce que la CI a testé, signé et scanné, et un tag déplacé après coup
ne change rien. Après chaque publication sur `main`, on remet les digests à
jour :

```bash
python3 scripts/pin_images.py
git diff k8s/overlays/cloud
kubectl apply -k k8s/overlays/cloud
```

Depuis cette version, la CI publie les images pour `linux/amd64` et
`linux/arm64`, elles tournent donc aussi sur Minikube sur nos Mac.

Pour refuser en plus toute image qui n'a pas été signée par notre CI, on
installe Kyverno puis notre politique :

```bash
kubectl create -f https://github.com/kyverno/kyverno/releases/download/v1.20.0/install.yaml
kubectl -n kyverno wait --for=condition=Available deployment --all --timeout=180s
kubectl apply -f k8s/policies/verify-images.yaml
```

La politique vérifie avec Cosign, au moment de créer le pod, que l'image vient
de `ghcr.io/tacoao/chronoseal/` et qu'elle porte une signature émise par un
workflow de `Tacoao/chronoseal` sur `main`. Sinon le pod est refusé. Elle ne
concerne pas les images locales `chronoseal/*:dev` de l'overlay `minikube`.

On fixe la version de Kyverno, parce que la 1.20 n'accepte plus les anciennes
`ClusterPolicy`. Notre politique est une `ImageValidatingPolicy`, le format qui
les remplace.

Pour voir un refus, il suffit de viser le manifeste arm64 seul. La CI signe
l'index qui regroupe les deux architectures, pas chaque manifeste :

```bash
IMAGE=ghcr.io/tacoao/chronoseal/capsule-service
kubectl -n chronoseal run essai --dry-run=server \
  --image=$IMAGE@sha256:f98c47f6bf418f11a19f398f706ce7db84b169b06c076572eff196ce2c23e05d
```

La réponse doit contenir `Image non signée par la CI de Chronoseal sur main`.

## Déployer dans un cloud

Rien dans les manifestes n'est propre à Minikube, à part l'overlay qui utilise
des images locales. Sur un cluster managé (AKS, GKE, EKS...), les étapes sont
les mêmes, avec l'overlay `cloud` :

1. créer le cluster et récupérer son contexte `kubectl` ;
2. `istioctl install --set profile=default -y` ;
3. créer les trois secrets comme plus haut, avec un vrai certificat pour le
   domaine choisi (cert-manager et Let's Encrypt par exemple) ;
4. `python3 scripts/pin_images.py` puis `kubectl apply -k k8s/overlays/cloud` ;
5. relever l'adresse publique de la gateway et la faire pointer par le DNS :

```bash
kubectl -n istio-system get service istio-ingressgateway
```

La classe de stockage par défaut du fournisseur sert pour le volume de
PostgreSQL. Pour une vraie production, on prendrait plutôt une base managée et
on retirerait le StatefulSet.

## Voir la répartition des appels gRPC

gRPC garde une connexion HTTP/2 ouverte. Sans service mesh, le Service
Kubernetes équilibre au niveau TCP et tous les appels d'un client partiraient
vers la même réplique. Envoy répartit chaque requête, et on voit des scellements
dans les logs des deux répliques.

```bash
kubectl -n chronoseal logs -l app=seal-service -c seal-service --prefix | grep scellée
```

Sur huit capsules déposées, chaque réplique en a scellé quatre.

## Tester un service sans la gateway

`kubectl port-forward` entre directement dans le pod, sans passer par Envoy ni
par les règles d'autorisation :

```bash
kubectl -n chronoseal port-forward service/capsule-service 8080:8080
curl -s http://localhost:8080/actuator/health
```

Si le port 8080 est déjà pris sur votre machine, prenez-en un autre à gauche,
par exemple `18080:8080`.

## Publier sur Docker Hub

La CI publie sur GHCR. Les deux images sont aussi sur Docker Hub, sous
`isolant/chronoseal-capsule-service` et `isolant/chronoseal-seal-service`, avec
les tags `0.1.0` et `latest`. On ne les a pas reconstruites, on a copié les
images de GHCR par leur digest. Le contenu est donc exactement celui que la CI a
testé et signé.

```bash
docker login
docker buildx imagetools create \
  -t docker.io/<compte>/chronoseal-seal-service:0.1.0 \
  ghcr.io/tacoao/chronoseal/seal-service@sha256:<digest>
```

La signature Cosign et les attestations restent sur GHCR, elles ne suivent pas
la copie.

## Nettoyer

Pour s'arrêter en gardant les capsules, `minikube stop` suffit. Pour tout
supprimer :

```bash
kubectl delete -k k8s/overlays/minikube
kubectl wait --for=delete pv --all --timeout=60s
kubectl -n istio-system delete secret chronoseal-tls
minikube stop
```

La première commande supprime le namespace, donc aussi le volume de PostgreSQL
et les secrets. Les capsules sont perdues, et la clé maîtresse avec elles si
elle n'a pas été sauvegardée.

La deuxième attend que le volume soit vraiment effacé. Si Minikube s'arrête
avant, PostgreSQL retrouve les anciennes données au déploiement suivant et
refuse le nouveau mot de passe (`password authentication failed`).

Si Kyverno a été installé :

```bash
kubectl delete -f k8s/policies/verify-images.yaml
kubectl delete -f https://github.com/kyverno/kyverno/releases/download/v1.20.0/install.yaml
kubectl delete validatingwebhookconfigurations,mutatingwebhookconfigurations \
  -l webhook.kyverno.io/managed-by=kyverno
```

La dernière commande enlève les webhooks que Kyverno laisse derrière lui. Sans
elle, ils peuvent bloquer la création de nouveaux pods.
