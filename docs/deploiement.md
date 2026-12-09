# Déploiement local sur Minikube

Il faut Docker, Minikube, kubectl (Kustomize est inclus), `istioctl` et
`openssl`. On a tout rejoué depuis un clone propre le 27 novembre 2026, sur un
Mac Apple Silicon avec Minikube 1.39, Kubernetes 1.37 et Istio 1.32.

```bash
minikube start --cpus=2 --memory=3500 --driver=docker
```

Par défaut, Docker Desktop donne à peine 4 Go à ses conteneurs, et Minikube
refuse de démarrer si on lui en demande davantage. 3,5 Go suffisent pour Istio
et nos trois pods. Si vous avez donné plus de mémoire à Docker Desktop, vous
pouvez augmenter `--memory`.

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

## Créer la clé maîtresse

Sans clé, seal-service ne démarre pas. On la met dans un Secret créé à la main,
jamais dans le dépôt. Le namespace est créé à partir du dépôt, pour qu'il ait
tout de suite le label d'Istio.

```bash
kubectl apply -f k8s/base/namespace.yaml
kubectl -n chronoseal create secret generic seal-master-key \
  --from-literal=key-id=k1 \
  --from-literal=master-key="$(openssl rand -base64 32)"
```

Si ce Secret est perdu, toutes les capsules deviennent illisibles. En dehors
d'un test, il faut le sauvegarder.

## Déployer

```bash
kubectl apply -k k8s/overlays/minikube
kubectl -n chronoseal get deployments,pods,services
```

| Ressource | Répliques | Exposition |
|---|---:|---|
| `capsule-service` | 1 (base encore en mémoire) | gateway, `/api/capsules` |
| `seal-service` | 2 (sans état) | interne, gRPC 50051 |

La base `k8s/base` pointe vers les images publiées par la CI sur GHCR. Elle
s'applique avec `kubectl apply -k k8s/base`, mais ces images sont construites
pour `linux/amd64` seulement. Sur un Mac Apple Silicon, les pods restent en
`ImagePullBackOff` avec `no match for platform in manifest`. Sur nos machines,
il faut donc passer par l'overlay `minikube`.

## Passer par la gateway

La Gateway Istio écoute sur le port 80 de l'ingress gateway, et le
VirtualService ne route que `/api/capsules`. Actuator et seal-service ne sont
pas joignables depuis l'extérieur.

```bash
kubectl -n istio-system port-forward deployment/istio-ingressgateway 31380:8080
```

Dans un autre terminal :

```bash
curl -s -X POST http://localhost:31380/api/capsules \
  -H 'Content-Type: application/json' \
  -d '{"title": "Test", "message": "Bonjour le futur", "unlockAt": "2030-01-01T00:00:00Z"}'
curl -s http://localhost:31380/api/capsules
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:31380/actuator/health   # 404
```

Pendant notre test, le dépôt a répondu 201 avec l'empreinte, la liste 200 et
Actuator 404. Une capsule datée de quinze secondes plus tard a répondu 423 sur
`/content`, puis 200 avec le message et le sel une fois l'heure passée, et
`SHA-256(sel || message)` redonnait bien l'empreinte du dépôt.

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

```bash
kubectl delete -k k8s/overlays/minikube
minikube stop
```
