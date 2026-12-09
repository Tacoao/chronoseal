"use strict";

const API = "/api/capsules";
const list = document.getElementById("capsules");
const emptyMessage = document.getElementById("vault-empty");
const template = document.getElementById("capsule-template");
const form = document.getElementById("deposit-form");
const depositStatus = document.getElementById("deposit-status");
const dateFormat = new Intl.DateTimeFormat("fr-FR", { dateStyle: "long", timeStyle: "short" });

let capsules = [];

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", Accept: "application/json" },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(body.detail || `Le serveur a répondu ${response.status}.`);
  }
  return body;
}

function remainingText(unlockAt) {
  let seconds = Math.max(0, Math.round((unlockAt - Date.now()) / 1000));
  const days = Math.floor(seconds / 86400);
  seconds %= 86400;
  const clock = [Math.floor(seconds / 3600), Math.floor((seconds % 3600) / 60), seconds % 60]
    .map((part) => String(part).padStart(2, "0"))
    .join(":");
  return days > 0 ? `Scellée encore ${days} j ${clock}` : `Scellée encore ${clock}`;
}

function refreshCountdowns() {
  for (const item of list.children) {
    const unlockAt = Number(item.dataset.unlockAt);
    const countdown = item.querySelector(".capsule-countdown");
    if (unlockAt > Date.now()) {
      countdown.textContent = remainingText(unlockAt);
    } else if (!item.classList.contains("unlocked")) {
      item.classList.add("unlocked");
      countdown.textContent = "Ouvrable depuis le " + dateFormat.format(unlockAt);
    }
  }
}

function render() {
  list.replaceChildren(
    ...capsules.map((capsule) => {
      const item = template.content.firstElementChild.cloneNode(true);
      item.dataset.id = capsule.id;
      item.dataset.unlockAt = String(Date.parse(capsule.unlockAt));
      item.querySelector(".capsule-title").textContent = capsule.title;
      const author = capsule.author ? `Signée par ${capsule.author}, ` : "";
      item.querySelector(".capsule-meta").textContent =
        `${author}déposée le ${dateFormat.format(Date.parse(capsule.createdAt))}`;
      item.querySelector(".open-button").addEventListener("click", () => openCapsule(item, capsule));
      return item;
    }),
  );
  emptyMessage.hidden = capsules.length > 0;
  refreshCountdowns();
}

async function loadCapsules() {
  capsules = await request(API);
  render();
}

function hexToBytes(hex) {
  return Uint8Array.from(hex.match(/../g) || [], (pair) => parseInt(pair, 16));
}

async function commitmentOf(saltHex, message) {
  const salt = hexToBytes(saltHex);
  const text = new TextEncoder().encode(message);
  const data = new Uint8Array(salt.length + text.length);
  data.set(salt);
  data.set(text, salt.length);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function openCapsule(item, capsule) {
  const button = item.querySelector(".open-button");
  const proof = item.querySelector(".capsule-proof");
  button.disabled = true;
  try {
    const opened = await request(`${API}/${capsule.id}/content`);
    item.querySelector(".capsule-message").textContent = opened.message;
    item.querySelector(".capsule-content").hidden = false;
    item.classList.add("opened");
    button.hidden = true;
    if (!window.crypto?.subtle) {
      proof.textContent = "Empreinte non vérifiée : le navigateur ne le permet qu'en HTTPS.";
    } else if ((await commitmentOf(opened.salt, opened.message)) === capsule.commitment) {
      proof.textContent = `Empreinte vérifiée : le message n'a pas changé depuis le dépôt (${capsule.commitment}).`;
      proof.classList.add("verified");
    } else {
      proof.textContent = "L'empreinte ne correspond pas : le message a été modifié après le dépôt.";
      proof.classList.add("mismatch");
    }
  } catch (error) {
    proof.textContent = error.message;
    proof.classList.add("mismatch");
    item.querySelector(".capsule-content").hidden = false;
    button.disabled = false;
  }
}

function defaultUnlockDate() {
  const inOneHour = new Date(Date.now() + 3600 * 1000);
  inOneHour.setSeconds(0, 0);
  return new Date(inOneHour.getTime() - inOneHour.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  depositStatus.classList.remove("error");
  if (!form.reportValidity()) {
    return;
  }
  const button = form.querySelector("button");
  const fields = new FormData(form);
  button.disabled = true;
  depositStatus.textContent = "Scellement en cours…";
  try {
    const capsule = await request(API, {
      method: "POST",
      body: JSON.stringify({
        title: fields.get("title"),
        author: fields.get("author") || null,
        message: fields.get("message"),
        unlockAt: new Date(fields.get("unlockAt")).toISOString(),
      }),
    });
    depositStatus.textContent = `Message scellé. Gardez son empreinte pour vérifier le contenu plus tard : ${capsule.commitment}`;
    form.reset();
    form.elements.unlockAt.value = defaultUnlockDate();
    await loadCapsules();
  } catch (error) {
    depositStatus.textContent = error.message;
    depositStatus.classList.add("error");
  } finally {
    button.disabled = false;
  }
});

form.elements.unlockAt.value = defaultUnlockDate();
loadCapsules().catch((error) => {
  emptyMessage.hidden = false;
  emptyMessage.textContent = `Impossible de charger les capsules : ${error.message}`;
});
setInterval(refreshCountdowns, 1000);
