import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Alert, Box, Button, Chip, CircularProgress, IconButton, Menu, MenuItem, Stack,
  Table, TableBody, TableCell, TableHead, TableRow, TextField, Tooltip, Typography,
} from "@mui/material";
import SendIcon from "@mui/icons-material/Send";
import MicIcon from "@mui/icons-material/Mic";
import MicOffIcon from "@mui/icons-material/MicOff";
import VolumeUpIcon from "@mui/icons-material/VolumeUp";
import VolumeOffIcon from "@mui/icons-material/VolumeOff";
import AddCommentIcon from "@mui/icons-material/AddComment";
import HistoryIcon from "@mui/icons-material/History";
import PsychologyIcon from "@mui/icons-material/Psychology";
import AutoAwesomeIcon from "@mui/icons-material/AutoAwesome";
import DescriptionOutlinedIcon from "@mui/icons-material/DescriptionOutlined";
import BookmarkBorderIcon from "@mui/icons-material/BookmarkBorder";
import DeleteOutlineIcon from "@mui/icons-material/DeleteOutline";
import { api, getToken } from "../../api/client";
import { getUiConfig } from "../../api/uiConfig";

interface Action {
  kind: string;
  sql?: string; columns?: string[]; rows?: any[];
  widget?: any; dashboard_id?: number; job_id?: number; table?: string; content?: string;
  tool?: string; node_id?: string; title?: string; excerpt?: string;
  result?: any;
}
interface Msg { role: "user" | "assistant"; content: string; actions?: Action[] }
interface Conv { id: number; title: string }
interface Briefing { headline: string; lines: string[]; stale: string[]; findings: any[] }

const CONV_KEY = "upm.ai.conversation";
const SPEAK_KEY = "upm.ai.speak";
const BRIEF_KEY = "upm.ai.brief.dismissed"; // YYYY-MM-DD we last dismissed the briefing
const PREFILL_KEY = "upm.ai.prefill"; // one-shot message stashed by the Command Center
const SR: any = typeof window !== "undefined"
  ? (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition : null;

export default function ChatPanel({ height = 520 }: { height?: number | string }) {
  const nav = useNavigate();
  const [status, setStatus] = useState<{ enabled: boolean; provider: string; model?: string } | null>(null);
  const [voice, setVoice] = useState<{ in: boolean; out: boolean }>({ in: false, out: false });
  const [messages, setMessages] = useState<Msg[]>([]);
  const [convId, setConvId] = useState<number | null>(() => Number(localStorage.getItem(CONV_KEY)) || null);
  const [convs, setConvs] = useState<Conv[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const [speak, setSpeak] = useState(() => localStorage.getItem(SPEAK_KEY) === "1");
  const [histAnchor, setHistAnchor] = useState<HTMLElement | null>(null);
  const [briefing, setBriefing] = useState<Briefing | null>(null);
  const [memAnchor, setMemAnchor] = useState<HTMLElement | null>(null);
  const [mems, setMems] = useState<{ id: number; content: string }[]>([]);
  const [newFact, setNewFact] = useState("");
  const [topTable, setTopTable] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const recRef = useRef<any>(null);
  const mediaRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);

  useEffect(() => {
    api.get("/ai/status").then(({ data }) => setStatus(data)).catch(() => setStatus({ enabled: false, provider: "none" }));
    getUiConfig().then((c: any) => setVoice({ in: !!c.voice_in, out: !!c.voice_out })).catch(() => {});
    api.get<any[]>("/catalog/tables")
      .then(({ data }) => setTopTable(data.length ? [...data].sort((a, b) => b.row_count - a.row_count)[0].table_name : null))
      .catch(() => {});
    loadConvs();
    // Prefill from the Command Center ("Discuss with assistant" / anomaly chips): HomePage
    // stashes a message + clears the conversation key, so we open a fresh chat and send it.
    const prefill = localStorage.getItem(PREFILL_KEY);
    if (prefill) {
      localStorage.removeItem(PREFILL_KEY);
      send(prefill);
    } else {
      if (convId) loadConv(convId);
      // Proactive briefing — shown once per day in the empty state (the "good morning" moment).
      if (localStorage.getItem(BRIEF_KEY) !== new Date().toISOString().slice(0, 10)) {
        api.get<Briefing>("/insights/briefing").then(({ data }) => setBriefing(data)).catch(() => {});
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages, busy]);

  async function loadConvs() {
    try { const { data } = await api.get<Conv[]>("/ai/conversations"); setConvs(data); } catch { /* */ }
  }
  async function loadMems() {
    try { const { data } = await api.get("/ai/memory"); setMems(data); } catch { /* */ }
  }
  async function addFact() {
    const f = newFact.trim();
    if (!f) return;
    try { await api.post("/ai/memory", { content: f }); setNewFact(""); loadMems(); } catch { /* */ }
  }
  async function delMem(id: number) {
    try { await api.delete(`/ai/memory/${id}`); loadMems(); } catch { /* */ }
  }
  async function loadConv(id: number) {
    try {
      const { data } = await api.get(`/ai/conversations/${id}`);
      setConvId(id); localStorage.setItem(CONV_KEY, String(id));
      setMessages(data.messages.map((m: any) => ({ role: m.role, content: m.content, actions: m.actions })));
    } catch { newChat(); }
  }
  function newChat() { setConvId(null); localStorage.removeItem(CONV_KEY); setMessages([]); }

  function setLastAssistant(content: string, actions?: Action[]) {
    setMessages((m) => {
      const c = [...m];
      c[c.length - 1] = { role: "assistant", content, actions };
      return c;
    });
  }

  async function speakText(text: string) {
    if (!speak || !text) return;
    if (voice.out) {
      try {
        const res = await fetch("/api/ai/tts", {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${getToken()}` },
          body: JSON.stringify({ text: text.slice(0, 4000) }),
        });
        if (res.ok) { new Audio(URL.createObjectURL(await res.blob())).play(); return; }
      } catch { /* fall through to browser TTS */ }
    }
    window.speechSynthesis?.cancel();
    window.speechSynthesis?.speak(new SpeechSynthesisUtterance(text.slice(0, 600)));
  }

  async function send(text?: string) {
    const msg = (text ?? input).trim();
    if (!msg || busy) return;
    setMessages((m) => [...m, { role: "user", content: msg }, { role: "assistant", content: "" }]);
    setInput("");
    setBusy(true);
    let reply = "";
    let actions: Action[] = [];
    try {
      const res = await fetch("/api/ai/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${getToken()}` },
        body: JSON.stringify({ message: msg, conversation_id: convId }),
      });
      if (!res.ok || !res.body) throw new Error(`stream ${res.status}`);
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i: number;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const line = buf.slice(0, i).split("\n").find((l) => l.startsWith("data:"));
          buf = buf.slice(i + 2);
          if (!line) continue;
          const ev = JSON.parse(line.slice(5).trim());
          if (ev.type === "meta" && ev.conversation_id) {
            setConvId(ev.conversation_id); localStorage.setItem(CONV_KEY, String(ev.conversation_id));
          } else if (ev.type === "token") {
            reply += ev.text; setLastAssistant(reply);
          } else if (ev.type === "done") {
            reply = ev.reply ?? reply; actions = ev.actions || [];
            setLastAssistant(reply, actions);
          } else if (ev.type === "error") {
            setLastAssistant(`⚠️ ${ev.detail}`);
          }
        }
      }
      if (reply) speakText(reply);
      loadConvs();
    } catch (e: any) {
      setLastAssistant(`⚠️ ${e?.message || "request failed"}`);
    } finally {
      setBusy(false);
    }
  }

  // ----- mic: server STT (offline) preferred, else browser Web Speech -----
  async function toggleMic() {
    if (listening) {
      recRef.current?.stop?.();
      mediaRef.current?.stop?.();
      setListening(false);
      return;
    }
    if (voice.in && navigator.mediaDevices?.getUserMedia) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        const mr = new MediaRecorder(stream);
        chunksRef.current = [];
        mr.ondataavailable = (e) => chunksRef.current.push(e.data);
        mr.onstop = async () => {
          stream.getTracks().forEach((t) => t.stop());
          const blob = new Blob(chunksRef.current, { type: "audio/webm" });
          const fd = new FormData(); fd.append("file", blob, "audio.webm");
          try { const { data } = await api.post("/ai/stt", fd); if (data.text) send(data.text); } catch { /* */ }
        };
        mediaRef.current = mr; mr.start(); setListening(true);
      } catch { setListening(false); }
      return;
    }
    if (!SR) return;
    const rec = new SR();
    rec.lang = "en-US"; rec.interimResults = true; rec.continuous = false;
    rec.onresult = (e: any) => {
      const t = Array.from(e.results).map((r: any) => r[0].transcript).join("");
      setInput(t);
      if (e.results[e.results.length - 1].isFinal) { setListening(false); send(t); }
    };
    rec.onend = () => setListening(false);
    rec.onerror = () => setListening(false);
    recRef.current = rec; setListening(true); rec.start();
  }

  function toggleSpeak() {
    setSpeak((s) => { const n = !s; localStorage.setItem(SPEAK_KEY, n ? "1" : "0"); if (!n) window.speechSynthesis?.cancel(); return n; });
  }

  const micAvailable = voice.in || !!SR;

  return (
    <Box sx={{ display: "flex", flexDirection: "column", height }}>
      <Stack direction="row" alignItems="center" spacing={0.5} sx={{ px: 1, py: 0.5, borderBottom: 1, borderColor: "divider" }}>
        <PsychologyIcon fontSize="small" color="primary" />
        <Typography variant="caption" sx={{ fontWeight: 700 }}>Assistant</Typography>
        {status?.enabled && status.model && (
          <Tooltip title={`Model: ${status.provider} · ${status.model}`}>
            <Chip size="small" variant="outlined" label={status.model} sx={{ height: 18, fontSize: 10 }} />
          </Tooltip>
        )}
        <Box sx={{ flexGrow: 1 }} />
        <Tooltip title="What I remember"><IconButton size="small" onClick={(e) => { loadMems(); setMemAnchor(e.currentTarget); }}><BookmarkBorderIcon fontSize="small" /></IconButton></Tooltip>
        <Tooltip title="New chat"><IconButton size="small" onClick={newChat}><AddCommentIcon fontSize="small" /></IconButton></Tooltip>
        <Tooltip title="History"><IconButton size="small" onClick={(e) => { loadConvs(); setHistAnchor(e.currentTarget); }}><HistoryIcon fontSize="small" /></IconButton></Tooltip>
        <Tooltip title={`Voice replies: ${speak ? "on" : "off"}${voice.out ? " (local)" : ""}`}>
          <IconButton size="small" color={speak ? "primary" : "default"} onClick={toggleSpeak}>
            {speak ? <VolumeUpIcon fontSize="small" /> : <VolumeOffIcon fontSize="small" />}
          </IconButton>
        </Tooltip>
      </Stack>
      <Menu anchorEl={histAnchor} open={!!histAnchor} onClose={() => setHistAnchor(null)}>
        {convs.length === 0 && <MenuItem disabled>No past chats</MenuItem>}
        {convs.map((c) => (
          <MenuItem key={c.id} selected={c.id === convId} onClick={() => { loadConv(c.id); setHistAnchor(null); }}>
            {c.title || `Chat ${c.id}`}
          </MenuItem>
        ))}
      </Menu>
      <Menu anchorEl={memAnchor} open={!!memAnchor} onClose={() => setMemAnchor(null)}
        slotProps={{ paper: { sx: { width: 320, maxHeight: 380 } } }}>
        <Box sx={{ px: 1.5, py: 0.5 }}>
          <Typography variant="caption" sx={{ fontWeight: 700 }}>What I remember about you</Typography>
        </Box>
        {mems.length === 0 && <MenuItem disabled sx={{ fontSize: 13 }}>Nothing yet — I'll remember your preferences as we talk.</MenuItem>}
        {mems.map((m) => (
          <MenuItem key={m.id} disableRipple sx={{ whiteSpace: "normal", alignItems: "flex-start" }}>
            <Typography variant="body2" sx={{ flexGrow: 1, pr: 1 }}>{m.content}</Typography>
            <IconButton size="small" edge="end" onClick={() => delMem(m.id)}><DeleteOutlineIcon fontSize="small" /></IconButton>
          </MenuItem>
        ))}
        <Box sx={{ display: "flex", gap: 1, px: 1.5, py: 1, borderTop: 1, borderColor: "divider" }}>
          <TextField size="small" fullWidth placeholder="Add a fact…" value={newFact}
            onChange={(e) => setNewFact(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addFact(); } }} />
          <Button size="small" onClick={addFact} disabled={!newFact.trim()}>Add</Button>
        </Box>
      </Menu>

      {status && !status.enabled && (
        <Alert severity="info" sx={{ m: 1 }}>
          AI isn't configured. Set <code>UPM_LLM_PROVIDER</code> (anthropic / openai / ollama) + key/base URL.
        </Alert>
      )}
      <Box sx={{ flexGrow: 1, overflowY: "auto", p: 1.5, minHeight: 0 }}>
        {messages.length === 0 && briefing && (
          <BriefingCard
            b={briefing}
            onDiscuss={() => { setBriefing(null); send("Brief me on what needs attention right now, and explain the top anomalies."); }}
            onDismiss={() => { localStorage.setItem(BRIEF_KEY, new Date().toISOString().slice(0, 10)); setBriefing(null); }}
          />
        )}
        {messages.length === 0 && (
          <Box sx={{ p: 1 }}>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
              Ask about your data — I answer with real SQL, remember what you care about, and can
              search the knowledge base. 🎙️ tap the mic to talk; 🔊 to hear replies.
            </Typography>
            <Stack direction="row" gap={0.75} flexWrap="wrap">
              {[
                "Brief me on the network",
                topTable ? `What's in ${topTable}?` : "What tables do we have?",
                "Any anomalies in the last load?",
                "Search the knowledge base for the escalation policy",
              ].map((p) => (
                <Chip key={p} size="small" variant="outlined" label={p} onClick={() => send(p)}
                  sx={{ cursor: "pointer" }} />
              ))}
            </Stack>
          </Box>
        )}
        <Stack spacing={1.5}>
          {messages.map((m, i) => (
            <Box key={i} sx={{ alignSelf: m.role === "user" ? "flex-end" : "flex-start", maxWidth: "92%" }}>
              <Box sx={{
                p: 1.25, borderRadius: 2, whiteSpace: "pre-wrap", fontSize: 14,
                bgcolor: m.role === "user" ? "primary.main" : "grey.100",
                color: m.role === "user" ? "primary.contrastText" : "text.primary",
              }}>
                {m.content || (busy && m.role === "assistant" ? "▍" : "")}
              </Box>
              {m.actions?.map((a, j) => <ActionCard key={j} a={a} nav={nav} />)}
            </Box>
          ))}
          <div ref={endRef} />
        </Stack>
      </Box>
      <Stack direction="row" spacing={1} sx={{ p: 1, borderTop: 1, borderColor: "divider" }} alignItems="center">
        {micAvailable && (
          <Tooltip title={listening ? "Listening… tap to stop" : `Speak${voice.in ? " (local)" : ""}`}>
            <IconButton color={listening ? "error" : "default"} onClick={toggleMic}
              sx={listening ? { animation: "pulse 1.2s infinite", "@keyframes pulse": { "0%,100%": { opacity: 1 }, "50%": { opacity: 0.4 } } } : undefined}>
              {listening ? <MicIcon /> : <MicOffIcon />}
            </IconButton>
          </Tooltip>
        )}
        <TextField
          fullWidth size="small" placeholder={listening ? "Listening…" : "Ask the assistant…"} value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
          disabled={busy}
        />
        <IconButton color="primary" onClick={() => send()} disabled={busy || !input.trim()}><SendIcon /></IconButton>
      </Stack>
    </Box>
  );
}

function ActionCard({ a, nav }: { a: Action; nav: (p: string) => void }) {
  if (a.kind === "sql") {
    const cols = a.columns || [];
    return (
      <Box sx={{ mt: 0.5, border: 1, borderColor: "divider", borderRadius: 1, overflow: "hidden" }}>
        <Box component="pre" sx={{ m: 0, p: 1, bgcolor: "grey.900", color: "grey.100", fontSize: 11.5, overflow: "auto", whiteSpace: "pre-wrap" }}>{a.sql}</Box>
        {!!(a.rows && a.rows.length) && (
          <Box sx={{ maxHeight: 200, overflow: "auto" }}>
            <Table size="small" stickyHeader>
              <TableHead><TableRow>{cols.map((c) => <TableCell key={c} sx={{ fontWeight: 700 }}>{c}</TableCell>)}</TableRow></TableHead>
              <TableBody>
                {a.rows.slice(0, 10).map((r, i) => (
                  <TableRow key={i}>{cols.map((c) => <TableCell key={c}>{String(r[c] ?? "")}</TableCell>)}</TableRow>
                ))}
              </TableBody>
            </Table>
          </Box>
        )}
      </Box>
    );
  }
  if (a.kind === "remembered") {
    return <Chip size="small" sx={{ mt: 0.5 }} color="secondary" variant="outlined" icon={<PsychologyIcon />} label={`remembered: ${a.content}`} />;
  }
  if (a.kind === "created_dashboard") {
    return <Button size="small" sx={{ mt: 0.5 }} variant="outlined" onClick={() => nav(`/dashboards/${a.dashboard_id}`)}>✓ Open created dashboard</Button>;
  }
  if (a.kind === "created_job") {
    return <Chip size="small" sx={{ mt: 0.5 }} color="success" variant="outlined" label={`✓ created table ${a.table}`} onClick={() => nav("/catalog")} />;
  }
  if (a.kind === "proposed_widget") {
    return <Chip size="small" sx={{ mt: 0.5 }} variant="outlined" label={`proposed ${a.widget?.type} · ${a.widget?.title}`} />;
  }
  if (a.kind === "anomalies" && a.result) {
    const r = a.result;
    return (
      <Box sx={{ mt: 0.5, border: 1, borderColor: "divider", borderRadius: 1, p: 1 }}>
        <Typography variant="caption" sx={{ fontWeight: 700 }}>
          Anomalies · {r.dimension} on {r.metric} ({r.table})
        </Typography>
        <Stack direction="row" gap={0.5} flexWrap="wrap" sx={{ mt: 0.5 }}>
          {(r.anomalies || []).slice(0, 8).map((x: any, i: number) => (
            <Chip key={i} size="small" color={x.direction === "high" ? "error" : "warning"}
              variant="outlined" label={`${x.key}: ${Math.round(x.value)} (z=${x.score})`} />
          ))}
          {(!r.anomalies || r.anomalies.length === 0) && (
            <Typography variant="caption" color="text.secondary">no outliers beyond threshold</Typography>
          )}
        </Stack>
      </Box>
    );
  }
  if (a.kind === "table_profile" && a.result) {
    const m = a.result.meta || {};
    const cols = a.result.columns || [];
    return (
      <Box sx={{ mt: 0.5, border: 1, borderColor: "divider", borderRadius: 1, p: 1 }}>
        <Typography variant="caption" sx={{ fontWeight: 700 }}>
          {m.table} · {Number(m.row_count ?? 0).toLocaleString()} rows · {m.columns} columns
          {m.fresh_at && m.fresh_at !== "None" ? ` · as of ${String(m.fresh_at).slice(0, 16)}` : ""}
        </Typography>
        <Box sx={{ maxHeight: 240, overflow: "auto", mt: 0.5 }}>
          <Table size="small" stickyHeader>
            <TableHead><TableRow>
              {["column", "type", "distinct", "null %", "min", "max"].map((h) => (
                <TableCell key={h} sx={{ fontWeight: 700 }}>{h}</TableCell>
              ))}
            </TableRow></TableHead>
            <TableBody>
              {cols.slice(0, 60).map((c: any, i: number) => (
                <TableRow key={i}>
                  <TableCell>{c.name}</TableCell>
                  <TableCell>{c.type}</TableCell>
                  <TableCell>{c.distinct ?? ""}</TableCell>
                  <TableCell>{c.null_pct != null ? `${c.null_pct}%` : ""}</TableCell>
                  <TableCell>{String(c.min ?? "")}</TableCell>
                  <TableCell>{String(c.max ?? "")}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Box>
      </Box>
    );
  }
  if (a.kind === "briefing" && a.result) {
    return (
      <Box sx={{ mt: 0.5, border: 1, borderColor: "divider", borderRadius: 1, p: 1 }}>
        <Typography variant="caption" sx={{ fontWeight: 700 }}>Briefing</Typography>
        <Stack sx={{ mt: 0.5 }}>
          {(a.result.lines || []).map((l: string, i: number) => (
            <Typography key={i} variant="caption">{l}</Typography>
          ))}
        </Stack>
      </Box>
    );
  }
  if (a.kind === "doc") {
    return (
      <Box sx={{ mt: 0.5, border: 1, borderColor: "divider", borderRadius: 1, p: 1 }}>
        <Stack direction="row" alignItems="center" spacing={0.5}>
          <DescriptionOutlinedIcon fontSize="small" color="primary" />
          <Typography variant="caption" sx={{ fontWeight: 700, flexGrow: 1 }}>{a.title || a.node_id}</Typography>
          {a.node_id && (
            <Button size="small" onClick={() => nav("/knowledge")}>open in Knowledge</Button>
          )}
        </Stack>
        <Typography variant="caption" color="text.secondary" sx={{ display: "-webkit-box", WebkitLineClamp: 4, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
          {a.excerpt || (a.content || "").slice(0, 240)}
        </Typography>
      </Box>
    );
  }
  if (a.kind === "mcp" && a.content) {
    return (
      <Box sx={{ mt: 0.5, border: 1, borderColor: "divider", borderRadius: 1, overflow: "hidden" }}>
        <Typography variant="caption" sx={{ fontWeight: 700, px: 1, pt: 0.5, display: "block" }}>
          {a.tool}
        </Typography>
        <Box component="pre" sx={{ m: 0, p: 1, fontSize: 11.5, maxHeight: 200, overflow: "auto", whiteSpace: "pre-wrap" }}>
          {typeof a.content === "string" ? a.content : JSON.stringify(a.content, null, 2)}
        </Box>
      </Box>
    );
  }
  return null;
}

function BriefingCard({ b, onDiscuss, onDismiss }: {
  b: Briefing; onDiscuss: () => void; onDismiss: () => void;
}) {
  return (
    <Box sx={{ mb: 1.5, p: 1.5, borderRadius: 2, border: 1, borderColor: "primary.light",
      bgcolor: "primary.50", background: (t) => `linear-gradient(135deg, ${t.palette.primary.light}22, transparent)` }}>
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 0.5 }}>
        <PsychologyIcon fontSize="small" color="primary" />
        <Typography variant="subtitle2" sx={{ flexGrow: 1, fontWeight: 700 }}>Your briefing</Typography>
        <Button size="small" onClick={onDismiss}>Dismiss</Button>
      </Stack>
      <Stack spacing={0.25}>
        {b.lines.map((l, i) => <Typography key={i} variant="body2">{l}</Typography>)}
      </Stack>
      <Button size="small" variant="contained" sx={{ mt: 1 }} startIcon={<AutoAwesomeIcon />} onClick={onDiscuss}>
        Discuss with the assistant
      </Button>
    </Box>
  );
}
