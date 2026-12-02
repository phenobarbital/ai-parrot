# Voz para `ProgramAnalyst` con la infraestructura de ai-parrot

**Para**: el developer del módulo consumidor (tour "habla con el reporte").
**Contrato**: ai-parrot FEAT-941 — `sdd/specs/voice-speak-transcribe-endpoints.spec.md`.
Lo marcado **(nuevo)** existe a partir de la versión de ai-parrot que incluya FEAT-941.
Lo demás ya existe hoy.

---

## 0. Qué cambia respecto al flujo actual

| Paso | Hoy | Con ai-parrot |
|---|---|---|
| Transcripción | `POST /api/v1/speech/transcribe` propio, Gemini `gemini-3.8-flash` | `POST /api/v1/agents/transcribe/{agent}` **o** `WS /ws/transcribe/{agent}` **(nuevo)**; Gemini `gemini-3.6-flash` por defecto **(nuevo)** |
| Auth del WebSocket | "el navegador no manda `Authorization`" → se usó POST | subprotocolo `["jwt", token]`, como `/ws/voice` |
| Respuesta del agente | `POST /api/v1/agents/chat/{agent}` | **sin cambios** |
| A2UI | sobre `a2ui_envelope` en la respuesta | **sin cambios** |
| Voz sin avatar | `speechSynthesis` del navegador | `POST /api/v1/agents/speak/{agent}` **o** `WS /ws/speak/{agent}` **(nuevos)**: audio + texto por frase (subtítulos) |
| Voz con avatar | LiveAvatar FULL, `avatar.speak_text` por paso | **sin cambios** |

Se elimina: el endpoint `/api/v1/speech/transcribe` del servidor consumidor y el uso de
`speechSynthesis` en `narrator.ts`.

**HTTP o WebSocket lo decide el consumidor, paso a paso.** Ambos transportes devuelven el mismo
modelo de datos. La sección 9 ayuda a elegir.

---

## 1. Flujo de punta a punta

```
                 ┌──────────── front (Svelte) ────────────┐
micrófono ─▶ VAD del front (1,4 s de silencio) ─▶ cierre de la pregunta
                 │
                 ├─ STT ─────▶ POST /api/v1/agents/transcribe/{agent}         (multipart, WAV)
                 │        o ─▶ WS   /ws/transcribe/{agent}                    (PCM16 en vivo)  ── {text}
                 │
                 ├─ agente ──▶ POST /api/v1/agents/chat/{agent}  {query, session_id}
                 │                └─▶ response + a2ui_envelope  ─▶ se pinta el reporte (igual que hoy)
                 │
                 ├─ guion ───▶ explanation.ts parte la respuesta en pasos (igual que hoy)
                 │
                 └─ voz por paso:
                      sin avatar ─▶ POST /api/v1/agents/speak/{agent}  o  WS /ws/speak/{agent}
                                     └─▶ segmentos {text, audio} ─▶ audio + subtítulo + resaltado
                      con avatar ─▶ LiveAvatar FULL: avatar.speak_text {text}  (igual que hoy)
```

---

## 2. Autenticación

### HTTP
Igual que el resto de la API: `Authorization: Bearer <token>` (o la cookie de sesión de
navigator). Las vistas usan `@is_authenticated()` + `@user_session()`.

### WebSocket (`/ws/transcribe`, `/ws/speak`)
El navegador no puede mandar `Authorization` al abrir el WebSocket. El token va como
**subprotocolo**:

```ts
const ws = new WebSocket(`${WS_BASE}/ws/transcribe/${agent}`, ['jwt', token]);
```

- El servidor valida el JWT y responde el subprotocolo `jwt`. Nunca devuelve el token.
- Alternativa: abrir sin subprotocolo y mandar como **primer** mensaje
  `{"type":"auth","token":"<jwt>"}` en menos de 10 s.
- El servidor carga la **sesión de navigator** del usuario a partir del token. Si no hay sesión
  (expirada, logout), cierra el socket. Hace falta una sesión viva, no solo un JWT bien firmado.
- Con el socket abierto, el servidor vuelve a comprobar la sesión cada 30 s: si el usuario hace
  logout o la sesión expira, cierra con `4401` (motivo `session_expired`).
- Después aplica el mismo PBAC que en HTTP sobre `{agent}`.

**Códigos de cierre:**

| Código | Significado | Qué hacer en el front |
|---|---|---|
| `4400` | handshake mal formado | bug del cliente |
| `4401` | token inválido, sin sesión, sin `auth` a tiempo, o sesión terminada con el socket abierto (`session_expired`) | renovar sesión / re-login |
| `4403` | el usuario no tiene acceso a ese agente (PBAC) | ocultar la función de voz |
| `4404` | el agente no existe | revisar `{agent}` |
| `4503` | stack de voz no instalado en el servidor | degradar a texto |

### Configuración del servidor host (una vez)
Las rutas WS deben quedar **fuera del middleware de auth** del host, como ya pasa con
`/ws/voice` y `/api/v1/forms/*/audio/ws`. El handler hace su propia validación.

```python
auth.add_exclude_list('/ws/transcribe/*')
auth.add_exclude_list('/ws/speak/*')
```

Si no se excluyen, el handshake recibe `401` del middleware antes de llegar al handler.

**Instalación:** `ai-parrot-integrations[voice]` (incluye Moonshine, Supertonic, Polly y
faster-whisper; Gemini usa las credenciales de Google del servidor).

---

## 3. Paso 1 — Captura y silencios (front)

- **Formato**: PCM16 little-endian, mono, **16 kHz**. Es lo que `speech-input.svelte.ts` ya graba.
- **Fin de la pregunta: lo decide el front** (VAD del navegador). Los motores de transcripción
  usados aquí (Gemini por lotes, Moonshine) reciben el clip cerrado y no detectan silencios.
  El detector actual de 1,4 s sirve tal cual.
- **Límites que aplica el servidor**:
  - menos de 500 ms → se ignora (`recording_ignored` por WS);
  - más de 60 s → error (`AUDIO_TOO_LONG` por WS, `400` por HTTP).
- **Barge-in**: si el usuario empieza a hablar mientras se narra, corta la narración:
  `cancel` en `/ws/speak`, `pause()` del audio, o `avatar.interrupt` con avatar.

---

## 4. Paso 2 — Transcripción (STT)

### Backends

| `stt_backend` | Motor | Notas |
|---|---|---|
| `gemini` (alias `google`) | Gemini por lotes | **recomendado**. `stt_model` por defecto `gemini-3.6-flash` **(nuevo)** |
| `moonshine` | local, ONNX | **solo inglés**; muy rápido |
| `faster_whisper` | local | **es el valor por defecto si no mandas `stt_backend`** |
| `openai_whisper` (alias `openai`) | OpenAI | requiere `OPENAI_API_KEY` en el servidor |

`stt_model` **(nuevo)** se acepta solo con `gemini`. Valores: `gemini-3.6-flash` (defecto)
y `gemini-3.8-flash` (~2,5× más lento en llegar al primer token).
Cualquier otro valor devuelve error, nunca un fallback silencioso.

`language`: `es`, `es-ES`, `en-US`… Mándalo siempre; mejora precisión y latencia.

### Opción A — HTTP: `POST /api/v1/agents/transcribe/{agent}`

```ts
const form = new FormData();
form.append('audio', wavBlob, 'question.wav');   // WAV, WebM, OGG, MP3, M4A o FLAC
form.append('stt_backend', 'gemini');
form.append('language', 'es');
// form.append('stt_model', 'gemini-3.6-flash');  // opcional: es el defecto con gemini

const res = await fetch(`/api/v1/agents/transcribe/${agent}`, {
  method: 'POST',
  headers: { Authorization: `Bearer ${token}` },
  body: form,
});
const { text } = await res.json();               // {"text": "..."}  ("" si no se dijo nada)
```

Errores: `400` (sin audio, backend/modelo/idioma inválido; el cuerpo trae `field` y
`valid_backends` / `valid_models`), `502` (falló el motor), `503` (motor no instalado o no
configurado).

### Opción B — WebSocket **(nuevo)**: `/ws/transcribe/{agent}`

Solo transcribe: **no llama al agente**.

| Sentido | Mensaje | Campos |
|---|---|---|
| ← | `connected` / `auth_success` | `session_id` |
| → | `start_session` | `stt_backend?`, `stt_model?`, `language?` |
| ← | `session_started` | `input_format: "audio/pcm;rate=16000"`, `stt_backend`, `stt_model`, `language` |
| → | *binario* | PCM16 16 kHz; el primer frame tras cerrar una pregunta abre la siguiente |
| → | `stop_recording` | cierra la pregunta (lo dispara tu VAD) |
| → | `cancel_recording` | descarta la pregunta en curso |
| ← | `transcription` | `utterance_id`, `text`, `is_final: true`, `duration_ms`, `processing_ms` |
| ← | `recording_ignored` | `utterance_id`, `reason: "too_short"` |
| ← | `error` | `code`, `message`, `utterance_id?`, `field?`, `valid?` |
| ↔ | `ping`/`pong`, `end_session`/`session_ended` | |

Códigos de `error`: `BAD_REQUEST`, `SESSION_NOT_STARTED`, `AUDIO_TOO_LONG`,
`STT_UNAVAILABLE`, `STT_FAILED`.

```ts
const ws = new WebSocket(`${WS_BASE}/ws/transcribe/${agent}`, ['jwt', token]);
ws.binaryType = 'arraybuffer';

ws.onopen = () =>
  ws.send(JSON.stringify({ type: 'start_session', stt_backend: 'gemini', language: 'es' }));

// mientras se graba: cada ~100 ms un Int16Array de PCM 16 kHz
recorder.onFrame = (pcm: Int16Array) => ws.send(pcm.buffer);
// cuando el VAD del front detecta 1,4 s de silencio
vad.onSilence = () => ws.send(JSON.stringify({ type: 'stop_recording' }));

ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.type === 'transcription' && msg.text) askAgent(msg.text);   // § 5
  if (msg.type === 'error') showError(msg.code, msg.message);
};
ws.onclose = (ev) => { if (ev.code === 4401) reauthenticate(); };
```

Ventaja: el audio viaja mientras el usuario habla, así que al cerrar la pregunta no queda
ningún archivo por subir. Si el usuario hace otra pregunta mientras se transcribe la anterior,
las respuestas llegan en orden.

---

## 5. Paso 3 — Respuesta del agente (sin cambios)

```ts
const res = await fetch(`/api/v1/agents/chat/${agent}`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
  body: JSON.stringify({ query: text, session_id }),   // + la pista oculta actual, igual que hoy
});
const reply = await res.json();   // reply.response (texto), reply.a2ui_envelope (reporte)
```

- Usa el **mismo `session_id`** en toda la conversación (y en el avatar, si lo hay).
- `ProgramAnalyst` vive en vuestro módulo, pero es un agente de ai-parrot registrado en el
  `BotManager`: el endpoint lo resuelve igual que cualquier otro agente (PBAC, HITL, memoria,
  A2UI).

**Si el código del servidor necesita llamar al agente sin pasar por el navegador** (por
ejemplo, un handler propio que encadene STT y agente), puede hacerlo dentro del mismo proceso,
porque el agente está en el mismo `BotManager`:

```python
manager = request.app["bot_manager"]
bot = await manager.get_bot("pokemon_finance", request=request)   # con request se aplica PBAC
msg = await bot.ask(question=text, session_id=session_id, user_id=user_id)
# msg.response, msg.a2ui_envelope
```

Ojo con este atajo:
- sin `request=`, `get_bot` **no aplica PBAC**;
- `bot.ask()` directo se salta lo que añade `AgentTalk`: bots por usuario, sesión HITL,
  serialización del sobre de respuesta y la voz del avatar.

`AgentTalk` es la vista HTTP: no se instancia en proceso. Lo recomendado es que el front llame
a `/chat`: el salto extra cuesta poco y conserva todo.

---

## 6. Paso 4 — A2UI (sin cambios)

`reply.a2ui_envelope` trae el reporte como hoy. `explanation.ts` sigue partiendo la respuesta
en pasos y resaltando el componente de cada paso.

---

## 7. Paso 5 — Narración sin avatar **(nuevo)**

Sustituye a `speechSynthesis`. Cada llamada recibe un texto (un paso del tour) y devuelve
**segmentos por frase**: cada uno con su texto (el subtítulo) y su audio.

**Cuerpo / opciones** (iguales en HTTP y WS):

| Campo | Tipo | Notas |
|---|---|---|
| `text` | string | 1–5000 caracteres; el markdown se aplana |
| `tts_backend?` | `google` \| `supertonic` \| `polly` | por defecto, el del agente o `google` |
| `voice?` | string | id de voz del backend (p. ej. `Charon`, `Kore`) |
| `language?` | string | `es-ES`… |
| `audio_format?` | `audio/wav` \| `audio/mpeg` \| `audio/ogg` | preferencia; Google devuelve siempre WAV |

Voz por defecto: lo que mandes en la petición; si no, la configuración `speech_*` del agente
(`speech_voice`, `speech_language`…); si no, la del motor.

**Segmento:**

```jsonc
{ "index": 0, "text": "Las ventas subieron un 12 %.",
  "audio_base64": "UklGR…", "audio_format": "audio/wav", "duration_ms": 1840 }
```

### Opción A — HTTP: `POST /api/v1/agents/speak/{agent}`

```ts
const res = await fetch(`/api/v1/agents/speak/${agent}`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
  body: JSON.stringify({ text: step.text, language: 'es-ES' }),
});
const { text, segments } = await res.json();
await playSegments(segments, (s) => showSubtitle(s.text));

function b64ToBlob(b64: string, type: string): Blob {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type });
}

async function playSegments(segments: Segment[], onSegment: (s: Segment) => void) {
  for (const s of segments) {
    onSegment(s);                                        // subtítulo de esta frase
    const url = URL.createObjectURL(b64ToBlob(s.audio_base64, s.audio_format));
    const audio = new Audio(url);
    const ended = new Promise((r) => (audio.onended = r));
    await audio.play();
    await ended;
    URL.revokeObjectURL(url);
  }
}
```

Errores: `400` (texto vacío o > 5000, opción inválida: `field` / `valid`), `403` (PBAC),
`404` (agente), `502` (falló el motor), `503` (motor no instalado).
La respuesta llega cuando **todas** las frases están sintetizadas (en serie).

### Opción B — WebSocket: `/ws/speak/{agent}`

| Sentido | Mensaje | Campos |
|---|---|---|
| → | `speak` | `request_id`, + los campos del cuerpo |
| ← | `speech_segment` | `request_id` + campos del segmento, **en cuanto cada frase está lista** |
| ← | `speech_complete` | `request_id`, `segments` (cuántos) |
| → | `cancel` | `request_id?` |
| ← | `speech_cancelled` | `request_id` |
| ← | `error` | `code` (`BAD_REQUEST`, `TTS_UNAVAILABLE`, `TTS_FAILED`), `message`, `request_id?` |

- Una narración a la vez por conexión: un `speak` nuevo **cancela** el anterior. Encaja con
  "el usuario pasó al siguiente paso".
- Un error afecta solo a su `request_id`; la conexión sigue abierta.

```ts
const tts = new WebSocket(`${WS_BASE}/ws/speak/${agent}`, ['jwt', token]);
const queue: Segment[] = [];

function narrate(step: Step) {
  tts.send(JSON.stringify({ type: 'speak', request_id: step.id, text: step.text, language: 'es-ES' }));
}

tts.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.type === 'speech_segment') { queue.push(msg); pump(); }        // suena la 1.ª frase ya
  if (msg.type === 'speech_complete') markStepNarrated(msg.request_id);
};
```

Ventaja: la primera frase suena en cuanto se sintetiza, sin esperar al resto.

---

## 8. Paso 6 — Con avatar (sin cambios)

1. `POST /api/v1/avatar/fullmode/{agent}/start` con `{session_id, tenant_id?}` →
   `{session_id, livekit_url, livekit_client_token}`.
2. Conectar con `livekit-client`, pintar el vídeo.
3. Por paso: `avatar.speak_text {text}` en el topic `agent-control`.
4. Resaltado del tour: `avatar.speak_started` / `avatar.speak_ended` (el `source_event_id`
   coincide con el `event_id` de tu `speak_text`). Subtítulos: `avatar.transcription.chunk`.
5. Al salir: `POST /api/v1/avatar/fullmode/{agent}/stop`. Siempre, porque consume minutos.

Dos reglas al combinarlo con lo anterior:
- Si la transcripción es la de ai-parrot (§ 4), **ignorad los eventos `user.transcription`**
  del avatar. Si no, cada pregunta dispara dos turnos del agente.
- Con el avatar activo **no llaméis a `/speak`**: habla el avatar.

---

## 9. ¿HTTP o WebSocket?

| | HTTP | WebSocket |
|---|---|---|
| STT | una petición por pregunta, con el WAV completo al final | audio en vivo; al cerrar la pregunta ya está en el servidor |
| TTS | respuesta cuando están todas las frases | la 1.ª frase suena enseguida; cancelable |
| Barge-in | pausar el `<audio>` local | `cancel` + pausar |
| Infra | nada | excluir `/ws/transcribe/*` y `/ws/speak/*` del middleware de auth |
| Complejidad en el front | mínima | reconexión y códigos de cierre |

Combinaciones razonables: todo HTTP para empezar; WS en STT y TTS para la menor latencia;
o mixto (WS para TTS, donde más se nota).

---

## 10. Checklist de migración

- [ ] `stt_backend=gemini` + `language` en cada transcripción (sin `stt_backend` el servidor usa `faster_whisper`).
- [ ] Retirar `POST /api/v1/speech/transcribe` y `SPEECH_TO_TEXT_MODEL` del servidor consumidor.
- [ ] Sustituir `speechSynthesis` (`narrator.ts`) por `/speak` o `/ws/speak`.
- [ ] Subtítulos desde `segment.text`; resaltado del paso al empezar el primer segmento.
- [ ] Si se usa WS: excluir `/ws/transcribe/*` y `/ws/speak/*` en el auth del host y manejar `4401`/`4403`.
- [ ] Mismo `session_id` en chat y avatar.
- [ ] Con avatar: ignorar `user.transcription` y no llamar a `/speak`.
- [ ] Barge-in: cortar la narración cuando el VAD detecta voz.
