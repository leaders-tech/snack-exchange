const SNACKS = {
  apple: "🍎 Apple", banana: "🍌 Banana", cookie: "🍪 Cookie",
  popcorn: "🍿 Popcorn", pretzel: "🥨 Pretzel", chocolate: "🍫 Chocolate",
  orange: "🍊 Orange", grapes: "🍇 Grapes", strawberry: "🍓 Strawberry",
  watermelon: "🍉 Watermelon", peach: "🍑 Peach", mango: "🥭 Mango", kiwi: "🥝 Kiwi",
  carrot: "🥕 Carrot", cheese: "🧀 Cheese", sandwich: "🥪 Sandwich",
  croissant: "🥐 Croissant", pizza: "🍕 Pizza", chips: "🥔 Chips", peanuts: "🥜 Peanuts",
  donut: "🍩 Donut", cupcake: "🧁 Cupcake", candy: "🍬 Candy", lollipop: "🍭 Lollipop",
  "ice cream": "🍦 Ice cream",
};
const OTHER = "";  // dropdown value for "type your own"
const label = (name) => Object.hasOwn(SNACKS, name) ? SNACKS[name]
  : name === OTHER ? "✏️ Other…" : `🍽️ ${name}`;
const $ = (id) => document.getElementById(id);
const roomId = location.pathname.startsWith("/r/") ? location.pathname.slice(3) : null;

// An anonymous random id remembers which side this browser took. No sign-in.
function browserToken() {
  let token = null;
  try { token = localStorage.getItem("snack-token"); } catch {}
  if (!token) {
    token = Array.from(crypto.getRandomValues(new Uint8Array(16)),
      (b) => b.toString(16).padStart(2, "0")).join("");
    try { localStorage.setItem("snack-token", token); } catch {}
  }
  return token;
}
const token = browserToken();

let state = null;
let busy = false;
let mine = null;      // my picked snack
let theirs = null;    // someone else's picked snack
let editing = null;   // my snack being replaced
let renaming = false;
let drawn = "";       // what is on screen, so polling does not rebuild unchanged buttons

async function api(path, body) {
  const response = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: { "X-Player-Token": token, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

const person = (id) => state.members.find((member) => member.id === id);
const me = () => person(state.you);
const ownerOf = (snack) => state.members.find((member) => member.snacks.includes(snack));

function element(tag, className, text = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

function button(className, text, action) {
  const node = element("button", className, text);
  node.onclick = action;
  return node;
}

// While your offer is open, no snack can be picked or replaced.
const waiting = () => state.offers.some((o) => o.sender === state.you);

function snackItem(name, isMine) {
  const item = document.createElement("li");
  const picked = name === (isMine ? mine : theirs);
  const card = button("snack", "", () => {
    if (isMine) mine = picked ? null : name;
    else theirs = picked ? null : name;
    render();
  });
  const [icon, ...words] = label(name).split(" ");
  card.append(element("span", "icon", icon), element("span", "title", words.join(" ")));
  card.dataset.snack = name;
  card.disabled = waiting();
  card.classList.toggle("picked", picked);
  card.classList.toggle("offered", state.offers.some((o) => o.give === name || o.want === name));
  card.setAttribute("aria-pressed", String(picked));
  item.append(card);
  if (isMine && !state.locked && !waiting()) {
    const edit = button("edit", "✏️", () => { editing = name; render(); });
    edit.title = "Replace this snack";
    edit.setAttribute("aria-label", `Replace ${label(name)}`);
    item.append(edit);
  }
  return item;
}

function personCard(member) {
  const card = element("div", "person");
  card.dataset.name = member.name;
  const title = element("h2", "");
  const avatar = element("span", "avatar", [...member.name][0].toUpperCase());
  avatar.append(element("span", member.online ? "dot online" : "dot"));
  title.append(avatar, member.name);
  if (!member.online) title.append(element("span", "away", " · away"));
  const list = element("ul", "");
  list.append(...member.snacks.map((name) => snackItem(name, false)));
  card.append(title, list);
  return card;
}

function offerBox(offer) {
  const box = element("div", "box offer");
  const incoming = offer.receiver === state.you;
  const friend = person(incoming ? offer.sender : offer.receiver).name;
  box.append(element("p", "", incoming
    ? `${friend} offers ${label(offer.give)} for your ${label(offer.want)}`
    : `You offered ${label(offer.give)} for ${friend}'s ${label(offer.want)}. Waiting…`));
  const row = element("div", "row");
  const answer = (accept) => () => act("answer", { id: offer.id, accept });
  if (incoming) row.append(button("accept", "Accept", answer(true)), button("secondary decline", "Decline", answer(false)));
  else row.append(button("secondary cancel", "Cancel my offer", answer(false)));
  box.append(row);
  return box;
}

function hint() {
  const { you, last, members } = state;
  let result = "";
  if (last) {
    const friend = person(last.sender === you ? last.receiver : last.sender).name;
    const [gave, got] = last.sender === you ? [last.give, last.want] : [last.want, last.give];
    result = {
      accepted: `Swapped with ${friend}: you gave ${label(gave)} and got ${label(got)}. `,
      declined: `The offer with ${friend} was declined. `,
      cancelled: `The offer with ${friend} was cancelled. `,
    }[last.status];
  }
  if (members.length < 2) return "You are the only one here. Send the link to a friend.";
  if (waiting()) return "To pick other snacks, wait for an answer or cancel your offer.";
  if (state.offers.length) return result;
  if (!mine) return `${result}Tap one of your snacks.`;
  if (!theirs) return `${result}Now tap the snack you want.`;
  return "";
}

// Rebuild the dropdown only when its choices change, so the selection survives.
function options(select, names) {
  const key = JSON.stringify(names);
  if (select.dataset.names === key) return;
  const chosen = select.value;
  const had = select.dataset.names !== undefined;
  select.dataset.names = key;
  select.replaceChildren(...names.map((name) => new Option(label(name), name)));
  if (had && names.includes(chosen)) select.value = chosen;
}

function render() {
  const { you, members, offers, locked } = state;
  const entered = Boolean(you);
  $("room").hidden = !entered;
  $("enter").hidden = entered && !renaming;
  $("intro").hidden = entered;
  $("go").textContent = entered ? "Save name" : "Enter room";
  if (!entered) {
    const names = members.map((member) => member.name).join(", ");
    $("intro").textContent = names ? `Already here: ${names}. Type your name to join.`
      : "Type your name to enter the room.";
    return;
  }
  if (!me().snacks.includes(mine)) mine = null;
  if (!theirs || !ownerOf(theirs) || ownerOf(theirs).id === you) theirs = null;
  if (waiting()) mine = theirs = editing = null;
  if (locked || !me().snacks.includes(editing)) editing = null;

  const key = JSON.stringify([state, mine, theirs, editing]);
  if (key === drawn) return;
  drawn = key;

  $("who").textContent = `You are ${me().name}.`;
  $("offers").replaceChildren(...offers.map(offerBox));
  $("status").textContent = hint();
  $("mine").replaceChildren(...me().snacks.map((name) => snackItem(name, true)));
  const others = members.filter((member) => member.id !== you);
  $("others").replaceChildren(...(others.length ? others.map(personCard)
    : [element("p", "", "Nobody else yet.")]));

  const canOffer = mine && theirs;
  $("propose").hidden = !canOffer;
  if (canOffer) $("propose").textContent = `Offer ${label(mine)} to ${ownerOf(theirs).name} for ${label(theirs)}`;

  $("editor").hidden = !editing;
  if (editing) {
    $("editor-title").textContent = `Replace ${label(editing)} with:`;
    const used = members.flatMap((member) => member.snacks);
    options($("new"), [...Object.keys(SNACKS).filter((name) => !used.includes(name)), OTHER]);
    $("custom").hidden = $("new").value !== OTHER;
  }
}

async function refresh() {
  if (busy) return;
  try {
    const next = await api(`/api/rooms/${roomId}`);
    if (!busy) { state = next; render(); }
    if ($("error").dataset.kind === "load") $("error").textContent = "";
  } catch (error) {
    $("error").dataset.kind = "load";
    $("error").textContent = error.message;
  }
}

async function act(action, body) {
  if (busy) return false;
  busy = true;
  $("error").textContent = "";
  $("error").dataset.kind = "action";
  try {
    state = await api(`/api/rooms/${roomId}/${action}`, body);
    render();
    return true;
  } catch (error) {
    $("error").textContent = error.message;
    return false;
  } finally {
    busy = false;
  }
}

const onEnter = (input, action) => {
  input.onkeydown = (event) => { if (event.key === "Enter") action(); };
};

function savedName() {
  const name = $("name").value.trim();
  try { localStorage.setItem("snack-name", name); } catch {}
  return name;
}

async function enterRoom() {
  if (await act("join", { name: savedName() })) { renaming = false; render(); }
}

async function createRoom() {
  const name = savedName();
  if (!name) { $("error").textContent = "Type your name first"; return; }
  try {
    const { id } = await api("/api/rooms", {});
    await api(`/api/rooms/${id}/join`, { name });
    location.href = `/r/${id}`;
  } catch (error) { $("error").textContent = error.message; }
}

async function saveSnack() {
  const name = $("new").value === OTHER ? $("custom").value : $("new").value;
  if (await act("replace", { old: editing, new: name })) {
    editing = null;
    $("custom").value = "";
    render();
  }
}

try { $("name").value = localStorage.getItem("snack-name") || ""; } catch {}

if (roomId) {
  $("link").value = location.href;
  $("copy").onclick = async () => {
    try { await navigator.clipboard.writeText(location.href); $("copy").textContent = "Copied"; }
    catch { $("link").select(); }
  };
  $("go").onclick = enterRoom;
  onEnter($("name"), enterRoom);
  $("rename").onclick = () => { renaming = true; $("name").value = me().name; render(); $("name").focus(); };
  $("propose").onclick = async () => {
    if (await act("propose", { give: mine, want: theirs })) { mine = theirs = null; render(); }
  };
  $("new").onchange = () => {
    $("custom").hidden = $("new").value !== OTHER;
    if (!$("custom").hidden) $("custom").focus();
  };
  $("save-snack").onclick = saveSnack;
  onEnter($("custom"), saveSnack);
  $("close-editor").onclick = () => { editing = null; render(); };
  refresh();
  setInterval(refresh, 1500);
} else {
  $("intro").hidden = $("enter").hidden = false;
  $("intro").textContent = "Type your name, create a room and send the link to friends to swap snacks.";
  $("go").textContent = "Create a room";
  $("go").onclick = createRoom;
  onEnter($("name"), createRoom);
}
