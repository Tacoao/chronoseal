#!/usr/bin/env python3
"""Épingle dans l'overlay cloud le digest des images publiées sur GHCR par la CI."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CLOUD_OVERLAY = ROOT / "k8s" / "overlays" / "cloud" / "kustomization.yaml"
GHCR_REPOSITORY = "tacoao/chronoseal"
SERVICES = ("capsule-service", "seal-service")
MANIFEST_TYPES = (
    "application/vnd.oci.image.index.v1+json, "
    "application/vnd.docker.distribution.manifest.list.v2+json"
)


def published_digest(service: str, tag: str) -> str:
    repository = f"{GHCR_REPOSITORY}/{service}"
    token_url = f"https://ghcr.io/token?scope=repository:{repository}:pull"
    with urlopen(token_url, timeout=10) as response:
        token = json.load(response)["token"]
    request = Request(
        f"https://ghcr.io/v2/{repository}/manifests/{tag}",
        method="HEAD",
        headers={"Authorization": f"Bearer {token}", "Accept": MANIFEST_TYPES},
    )
    with urlopen(request, timeout=10) as response:
        return response.headers["Docker-Content-Digest"]


def pin(overlay: str, service: str, digest: str) -> str:
    image = re.escape(f"ghcr.io/{GHCR_REPOSITORY}/{service}")
    pattern = re.compile(rf"(- name: {image}\n\s+digest: )sha256:[0-9a-f]{{64}}")
    pinned, count = pattern.subn(rf"\g<1>{digest}", overlay)
    if count != 1:
        raise RuntimeError(f"Image {service} absente de {CLOUD_OVERLAY.relative_to(ROOT)}")
    return pinned


def main() -> int:
    tag = sys.argv[1] if len(sys.argv) > 1 else "latest"
    overlay = CLOUD_OVERLAY.read_text(encoding="utf-8")
    try:
        for service in SERVICES:
            digest = published_digest(service, tag)
            overlay = pin(overlay, service, digest)
            print(f"OK {service}:{tag} -> {digest}")
    except (URLError, RuntimeError) as error:
        print(f"ERREUR : {error}", file=sys.stderr)
        return 1
    CLOUD_OVERLAY.write_text(overlay, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
