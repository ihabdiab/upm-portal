import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Alert, Box, Button, Chip, CircularProgress, IconButton, Stack, Table, TableBody,
  TableCell, TableHead, TableRow, TextField, Typography,
} from "@mui/material";
import SendIcon from "@mui/icons-material/Send";
import { api } from "../../api/client";

interface Action {
  kind: string;
  sql?: string; columns?: string[]; rows?: any[];
  widget?: any; dashboard_id?: number; job_id?: number; table?: string;
}
interface Msg { role: "user" | "assistant"; content: string; actions?: Action[] }

export default function ChatPanel({ height = 520 }: { height?: number | string }) {
  const nav = useNavigate();
  const [status, setStatus] = useState<{ enabled: boolean; provider: string } | null>(null);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => { api.get("/ai/status").then(({ data }) => setStatus(data)).catch(() => setStatus({ enabled: false, provider: "none" })); }, []);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages, busy]);

  async function send() {
    const text = input.trim();
    if (!text || busy) return;
    const history = messages.map((m) => ({ role: m.role, content: m.content }));
    setMessages((m) => [...m, { role: "user", content: text }]);
    setInput("");
    setBusy(true);
    try {
      const { data } = await api.post("/ai/chat", { message: text, history });
      setMessages((m) => [...m, { role: "assistant", content: data.reply, actions: data.actions }]);
    } catch (e: any) {
      const detail = e?.response?.data?.detail || e.message;
      setMessages((m) => [...m, { role: "assistant", content: `⚠️ ${detail}` }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Box sx={{ display: "flex", flexDirection: "column", height }}>
      {status && !status.enabled && (
        <Alert severity="info" sx={{ m: 1 }}>
          AI isn't configured. Set <code>UPM_LLM_PROVIDER</code> (anthropic or openai) + key/base URL.
        </Alert>
      )}
      <Box sx={{ flexGrow: 1, overflowY: "auto", p: 1.5, minHeight: 0 }}>
        {messages.length === 0 && (
          <Typography variant="body2" color="text.secondary" sx={{ p: 1 }}>
            Ask about your data — e.g. “average CS traffic by region”, or “build a dashboard of
            drop rate by governorate”. I answer with real SQL over your DuckDB tables.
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
      <Stack direction="row" spacing={1} sx={{ p: 1, borderTop: 1, borderColor: "divider" }}>
        <TextField
          fullWidth size="small" placeholder="Ask the assistant…" value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
          disabled={busy}
        />
        <IconButton color="primary" onClick={send} disabled={busy || !input.trim()}><SendIcon /></IconButton>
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
