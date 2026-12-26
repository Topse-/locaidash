# Chat

A native chat tab between *Controls* and *History + Logs*: it talks directly
to the model that is loaded right now (Basalt → Strata → your added engines) —
no Open WebUI needed. Everything stays on your PC and inside your LAN/VPN —
with one exception the chat can trigger itself: the web search may download
the full text of its hits from the internet (marked below).

Related pages: [Library](library.md) · [Services](services.md) ·
[Phone and access](access.md) · [Security](security.md)

<p align="center">
  <img src="../../docs/screenshots/chat-en.png" alt="Chat tab on the PC: an answer with a table and a code block, the input frame with the active options below" width="700">
  <img src="../../docs/screenshots/chat-phone-en.png" alt="Chat on the phone in full-screen view" width="300">
</p>
<p align="center">
  <sub><b>Chat</b> — answers, input and active options on the PC, full screen on the phone (sample data)</sub>
  &nbsp;
  <img src="../../docs/screenshots/chat-gear-phone-en.png" alt="The chat's gear menu on the phone" width="220">
</p>
<p align="center">
  <sub><b>Gear menu</b> — modes on top, the groups folded</sub>
</p>
<p align="center">
  <img src="../../docs/screenshots/chat-account-settings.png" alt="The chat's gear menu on the PC with the Basics group unfolded" width="700">
</p>
<p align="center">
  <sub><b>Chat settings</b> — the same menu on the PC, <i>Basics</i> unfolded</sub>
</p>
<p align="center">
  <img src="../../docs/screenshots/chat-picker.png" alt="File picker in the input frame: a stored document of the chat is chosen for the next message" width="700">
</p>
<p align="center">
  <sub><b>File picker</b> — the chat's stored documents, right at the input</sub>
</p>

- **Streaming**: answers arrive token by token and the stop button aborts the
  run. Per answer the tab shows engine/model, tokens, tok/s and the time to the
  first token (like the speed test). Reasoning models get a collapsible
  thinking area.
- **Messages**: Markdown rendering (headings, bold, nested lists, tables with
  alignment, quotes, strikethrough, horizontal rules, code blocks — each with
  its own copy button — and links) and share as text, `.md` download or the
  system share menu. Under each answer a *Summarize* button condenses it into a
  short note and a *Memory* button suggests an entry worth keeping (see below).
- **Attachments without the picker**: Ctrl+V (a screenshot or file from the
  clipboard) and dragging a file onto the chat pane attach it like the 📎
  button does. Documents use the same 2.5 MB cap; larger JPEG, PNG and WebP
  images are resized before upload (see *Images* below).
- **Voice input** (admin only): the microphone button next to the „+" button
  records speech on the Phone; a local faster-whisper venv transcribes it and
  the text lands in the input field, ready to edit before sending. The audio
  never leaves the PC — no browser speech recognition, no cloud. Setup once:
  `templates/whisper/README.md` (own venv + model download, then `chat.whisper`
  in `config.json`; off by default). All components are installed separately by
  the user under permissive licenses (MIT / BSD); nothing is bundled — see
  [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md).
- **Context hint**: a small line inside the input frame shows the open chat's rough
  context size (≈ characters/4 tokens + message count) — a guideline, not an
  exact measure.
- **Gear menu (⚙)**: redesigned (17.12.) — the *modes* row at the top (see
  below), then a collapsed *Basic* section (the per-chat prompt, the
  temperature slider and the web search *sources*, admin only, plus the memory
  list and the prompt *collection*) and *Manage* (the chat folder, *Pin* — keeps
  a chat at the front tab row with a 📌 — the library and a full-text search
  over the saved chats); print and share sit at the end of the same menu.
  Prompts follow a priority: per-chat prompt > personal default (set in the
  gear, stored in `data/chat-settings.json`) > bundled default.
- **Temperature** (gear): a slider from 0.0 to 1.5. With no value set the model
  keeps its own default (for Qwen4's thinking mode that is 1.0 — the officially
  recommended setting).
- **Modes (gear)**: toggles remembered **per device** (17.12.: one set for the
  whole device instead of per chat — the last used state wins; the old per-chat
  values are migrated once) and, if they change the answer, shown as small chips in
  the input frame while active (*Research*, *Detailed*, *CJK filter*, *Library
  only*, *Citations*):
  - *Research* digs deeper in the web search: more search rounds, more hits as
    context and sub-questions instead of a single query. It also raises the
    caps for the full texts the search downloads from the internet: 8 pages
    and 24,000 characters instead of 3–5 and 12,000;
  - *Detailed* asks the model for a long, structured answer instead of the
    short-and-clear default;
  - *CJK filter* hard-bans Chinese/Japanese/Korean characters in the answer
    (Basalt ≥ 0.7.2, per-request `script_filter: ban-cjk`; older engines ignore
    it). It applies only when the last user question is detected as German-like;
    a genuine Chinese question keeps its Chinese answer, and English questions
    are not affected.
  - *Follow-ups* (18.12., default on): after an answer the model suggests two
    or three follow-up questions as tappable chips under it (admin and family
    chats both);
  - *Autocomplete* (18.12., default on, see below);
  - *Answer only from the library* (18.12., default off, only with a library
    enabled): strict mode — every question searches the library, even when the
    quick RAG toggle is off;
  - *Cite sources* (18.12., default off): the answer names the documents and
    pages it used.
- **Autocomplete** (18.12.): while typing, a suggestion menu opens above the
  input field — your own saved questions (the *collection*: star a suggestion
  to keep it, a pencil edits it, the gear's *Basic* section lists all entries)
  and your own older questions from **every** chat, ordered by how often they
  are used (stage 2, 18.12.: admins get a read-only index over all admin chats
  on the PC, family devices only their own local chats from the browser's
  storage). Arrow keys pick, Tab/Enter takes the row, Escape closes; a „New
  entry" row saves the typed text. Storage follows the role: admin entries live
  in `data/prompts.json` (all admin devices sync through it), family entries
  stay in the device's browser storage — never on the server.
- **Timestamps & regenerate** (17.12.): every message shows its time
  (TT.MM.JJJJ HH:MM:SS); a small ↻ *Regenerate* under the last answer re-sends
  the same question — the question stands (with its timestamp), only the
  answer is written anew.
- **Admin chats** are stored on the PC in `data/chats/<id>/chat.json`: a tab row
  for the last five chats plus a *More ...* dialog for the rest, readable folder
  names (the first prompt becomes the title), an optional per-chat system prompt,
  delete, and an automatic summary when a chat gets long (a dashed marker line
  replaces the old pages).
- **Family devices**: chat is **off by default**. An admin enables it per
  device on the *Devices* page (*Allow chat*). Family chats are **never stored
  on the server** — only in that browser's localStorage — and use a fixed,
  simple prompt with answer-length limits (`chat.family` in `config.json`).
- **Web search** (toggle at the input): the loaded model first judges whether
  the question actually needs current information — greetings, small talk and
  pure knowledge questions skip the search silently, like the built-in search
  of other chat apps. When it does, locAIdash queries your local SearXNG and
  then **downloads the top hit pages in full — one of exactly two features that
  load content from the public internet** (`chat_search_rounds` →
  `_chat_fetch_articles` → `_chat_fetch_page_text`): http/https HTML/text pages
  only, no PDFs, with size, timeout and character caps; it never uploads
  anything. The *Research* mode only raises those caps (8 full texts and
  24,000 characters instead of 3–5 and 12,000). A small note under your
  question shows the hit count — or a clear message when there are no hits or
  SearXNG is not answering. Below the answer a *Sources* list links the hits
  (stored with the message). SearXNG must have the `json` format enabled;
  without SearXNG or without hits the chat simply continues. The gear's *Sources*
  (admin only) lists preferred and excluded sites — entries are reduced to bare
  hostnames (up to 20 each). When an admin opens the chat tab while SearXNG is
  stopped, locAIdash starts it once per session automatically; a short hint
  appears before that.
- **Refresh & identity**: a small ⟳ sign next to the web-search toggle reloads
  the current chat and the chat list — messages written from another device
  (phone) appear after pressing it (a running answer is never touched). The
  server also appends a runtime line naming the active engine/model, so the
  assistant can answer which model it is.
- **Memory**: the *Memory* button under an answer suggests a one/two-sentence
  entry worth keeping. The gear's *Memory* entry lists the saved entries — view,
  edit and delete (admin: `data/memory.json`; family devices: that browser's
  localStorage).
- **Documents**: the 📎 button also accepts `.txt`, `.md`, `.docx` and `.pdf`
  files (max 2.5 MB). PDF text is extracted with standard-library code; a
  scanned PDF (no text layer) is read by an optional OCR helper (set up once:
  `templates/ocr/README.md`, then `chat.ocr` in `config.json`). Without OCR a
  scan gets a clear message — attach it as a photo instead, the vision model
  can read images. Big documents (more than
  ~12,000 characters of extracted text)
  are used in three parts: the beginning goes in verbatim, a keyword search
  digs through the rest (hits keep their original line numbers), and overview
  questions („what is this about?") or questions without a search hit get a
  bounded summary of the remainder instead. A marker line tells the model
  exactly which parts are visible — so its answer never claims more (or less)
  than it actually got. The extracted text is context for that one answer. On
  family devices the attachment is capped at `chat.family.doc_max_chars`
  characters (default 2000).
- **Attachment archive**: attachments stay in the chat folder
  (`data/chats/<id>/attachments/`) — documents and images — and later questions
  in the same chat can use them again without re-attaching. A single stored
  document is searched like a fresh attachment (small ones in full, big ones
  head + hits with their line numbers, no hit -> named only); if several
  documents are stored and the question names none, nothing is searched and
  the model first asks which one is meant — naming a file in the question
  picks it directly, and a bare pick („the second one") keeps the topic of the
  previous question. Next to the chat input a small file picker lists the
  chat's stored documents — the pick travels with the next message, so the
  model consults exactly that file. Images are listed by name (their bytes are never
  re-sent), and an honest marker line tells the model exactly what it sees.
  Admin chats only — family chats stay in the browser and nothing is stored
  server-side.
- **Large documents and the library**: documents over the 2.5 MB attachment
  cap, folder imports and the local RAG search live in the library — see the
  [Library](library.md) page (its *Fetch link* button is the second feature
  that loads from the public internet).
- **Umlaut chips**: on an English keyboard type `ae`, `oe` or `ue` inside a word
  and tap the suggested chip to get ä/ö/ü — in the chat input, the prompt field
  and the memory text area. Nothing is replaced automatically.
- **Images**: the image button only appears when the loaded model is listed in
  `chat.vision_models` in `config.json`. Accepted formats: `.jpg`, `.jpeg`,
  `.png`, `.gif`, `.webp`, `.bmp`. Files up to 2.5 MB are sent unchanged.
  Larger JPEG, PNG and WebP images are resized and re-encoded as JPEG before
  upload; larger GIF and BMP files are refused.
- **One answer at a time**: while an answer runs, a second send is refused with
  a *busy* hint (no queue). With no model loaded the tab points to *Engines*.