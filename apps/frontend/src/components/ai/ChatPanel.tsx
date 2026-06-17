import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Alert, Box, Button, Chip, CircularProgress, Divider, IconButton, Menu, MenuItem, Stack,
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
import { api } from "../../api/client";

interface Action {
  kind: string;
  sql?: string; columns?: string[]; rows?: any[];
  widget?: any; dashboard_id?: number; job_id?: number; table?: string; content?: string;
}
interface Msg { role: "user" | "assistant"; content: string; actions?: Action[] }
interface Conv { id: number; title: string; updated_at?: string }

const CONV_KEY = "upm.ai.conversation";
const SPEAK_KEY = "upm.ai.speak";

// Web Speech API (Chrome/Edge). Degrades gracefully when unavailable.
const SR: any = typeof window !== "undefined"
  ? (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition : null;

export default function ChatPanel({ height = 520 }: { height?: number | string }) {
  const nav = useNavigate();
  const [status, setStatus] = useState<{ enabled: boolean; provider: string } | null>(null);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [convId, setConvId] = useState<number | null>(
    () => Number(localStorage.getItem(CONV_KEY)) || null,
  );
  const [convs, setConvs] = useState<Conv[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const [speak, setSpeak] = useState(() => localStorage.getItem(SPEAK_KEY) === "1");
  const [histAnchor, setHistAnchor] = useState<HTMLElement | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const recRef = useRef<any>(null);

  useEffect(() => {
    api.get("/ai/status").then(({ data }) => setStatus(data)).catch(() => setStatus({ enabled: false, provider: "none" }));
    loadConvs();
    if (convId) loadConv(convId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages, busy]);

  async function loadConvs() {
    try { const { data } = await api.get<Conv[]>("/ai/conversations"); setConvs(data); } catch { /* */ }
  }
  async function loadConv(id: number) {
    try {
      const { data } = await api.get(`/ai/conversations/${id}`);
      setConvId(id); localStorage.setItem(CONV_KEY, String(id));
      setMessages(data.messages.map((m: any) => ({ role: m.role, content: m.content, actions: m.actions })));
    } catch { newChat(); }
  }
  function newChat() {
    setConvId(null); localStorage.removeItem(CONV_KEY); setMessages([]);
  }

  function speakText(text: string) {
    if (!speak || !text || typeof window === "undefined" || !window.speechSynthesis) return;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(text.slice(0, 600)));
  }

  async function send(text?: string) {
    const msg = (text ?? input).trim();
    if (!msg || busy) return;
    setMessages((m) => [...m, { role: "user", content: msg }]);
    setInput("");
    setBusy(true);
    try {
      const { data } = await api.post("/ai/chat", { message: msg, conversation_id: convId });
      if (data.conversation_id && data.conversation_id !== convId) {
        setConvId(data.conversation_id);
        localStorage.setItem(CONV_KEY, String(data.conversation_id));
        loadConvs();
      }
      setMessages((m) => [...m, { role: "assistant", content: data.reply, actions: data.actions }]);
      speakText(data.reply);
    } catch (e: any) {
      const detail = e?.response?.data?.detail || e.message;
      setMessages((m) => [...m, { role: "assistant", content: `⚠️ ${detail}` }]);
    } finally {
      setBusy(false);
    }
  }

  function toggleMic() {
    if (!SR) return;
    if (listening) { recRef.current?.stop(); return; }
    const rec = new SR();
    rec.lang = "en-US"; rec.interimResults = true; rec.continuous = false;
    rec.onresult = (e: any) => {
      const t = Array.from(e.results).map((r: any) => r[0].transcript).join("");
      setInput(t);
      if (e.results[e.results.length - 1].isFinal) { setListening(false); send(t); }
    };
    rec.onend = () => setListening(false);
    rec.onerror = () => setListening(false);
    recRef.current = rec;
    setListening(true);
    rec.start();
  }

  function toggleSpeak() {
    setSpeak((s) => { const n = !s; localStorage.setItem(SPEAK_KEY, n ? "1" : "0"); if (!n) window.speechSynthesis?.cancel(); return n; });
  }

  return (
    <Box sx={{ display: "flex", flexDirection: "column", height }}>
      <Stack direction="row" alignItems="center" spacing={0.5} sx={{ px: 1, py: 0.5, borderBottom: 1, borderColor: "divider" }}>
        <PsychologyIcon fontSize="small" color="primary" />
        <Typography variant="caption" sx={{ fontWeight: 700, flexGrow: 1 }}>Assistant</Typography>
        <Tooltip title="New chat"><IconButton size="small" onClick={newChat}><AddCommentIcon fontSize="small" /></IconButton></Tooltip>
        <Tooltip title="History"><IconButton size="small" onClick={(e) => { loadConvs(); setHistAnchor(e.currentTarget); }}><HistoryIcon fontSize="small" /></IconButton></Tooltip>
        <Tooltip title={speak ? "Voice replies: on" : "Voice replies: off"}>
          <IconButton size="small" color={speak ? "primary" : "default"} onClick={toggleSpeak}>
            {speak ? <VolumeUpIcon fontSize="small" /> : <VolumeOffIcon fontSize="small" />}
          </IconButton>
        </Tooltip>
      </Stack>
      <Menu anchorEl={histAnchor} open={!!histAnchor} onClose={() => setHistAnchor(null)}>
        {convs.length === 0 && <MenuItem disabled>No past chats</MenuItem>}
        {convs.map((c) => (
          <MenuItem key={c.id} selected={c.id === convId}
            onClick={() => { loadConv(c.id); setHistAnchor(null); }}>
            {c.title || `Chat ${c.id}`}
          </MenuItem>
        ))}
      </Menu>

      {status && !status.enabled && (
        <Alert severity="info" sx={{ m: 1 }}>
          AI isn't configured. Set <code>UPM_LLM_PROVIDER</code> (anthropic / openai / ollama) + key/base URL.
        </Alert>
      )}
      <Box sx={{ flexGrow: 1, overflowY: "auto", p: 1.5, minHeight: 0 }}>
        {messages.length === 0 && (
          <Typography variant="body2" color="text.secondary" sx={{ p: 1 }}>
            Ask about your data — e.g. “average CS traffic by region”, or “build a dashboard of
            drop rate by governorate”. I remember our past chats and what you care about. 🎙️ tap the
            mic to talk; 🔊 toggle to hear replies.
          </Typography>
        )}
        <Stack spacing={1.5}>
          {messages.map((m, i) => (
            <Box key={i} sx={{ alignSelf: m.role === "user" ? "flex-end" : "flex-start", maxWidth: "92%" }}>
              <Box sx={{
                p: 1.25, borderRadius: 2, whiteSpace: "pre-wrap", fontSize: 14,
                bgcolor: m.role === "user" ? "primary.main" : "grey.100",
                color: m.role === "user" ? "primary.contrastText" : "text.primary",
              }}>
                {m.content}
              </Box>
              {m.actions?.map((a, j) => <ActionCard key={j} a={a} nav={nav} />)}
            </Box>
          ))}
          {busy && (
            <Stack direction="row" spacing={1} alignItems="center" sx={{ color: "text.secondary" }}>
              <CircularProgress size={16} /><Typography variant="caption">thinking…</Typography>
            </Stack>
          )}
          <div ref={endRef} />
        </Stack>
      </Box>
      <Stack direction="row" spacing={1} sx={{ p: 1, borderTop: 1, borderColor: "divider" }} alignItems="center">
        {SR && (
          <Tooltip title={listening ? "Listening… tap to stop" : "Speak"}>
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
  return null;
}
