import { ReactNode } from "react";
import { Box, Link, Typography } from "@mui/material";

/**
 * Minimal Obsidian-flavored Markdown renderer (no external deps): headings, bullet lists,
 * callouts (`> [!type] title`), bold, ==highlight==, and clickable [[wikilinks]]. Enough to
 * present ingested vault notes and the platform's own journal entries in a readable drawer.
 */

const CALLOUT_COLOR: Record<string, string> = {
  warning: "warning.main", danger: "error.main", bug: "error.main", failure: "error.main",
  tip: "success.main", success: "success.main", info: "info.main", note: "info.main",
  question: "secondary.main", faq: "secondary.main", abstract: "primary.main",
  summary: "primary.main", example: "primary.main", todo: "primary.main", quote: "text.secondary",
};

function inline(text: string, onLink?: (target: string) => void): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /\[\[([^\]|#]+)(?:\|([^\]]+))?\]\]|\*\*([^*]+)\*\*|==([^=]+)==|`([^`]+)`/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let k = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1] !== undefined) {
      const target = m[1].trim();
      const label = (m[2] ?? m[1]).trim();
      out.push(
        onLink
          ? <Link key={k++} component="button" type="button" onClick={() => onLink(target)}
              sx={{ verticalAlign: "baseline", fontSize: "inherit" }}>{label}</Link>
          : <b key={k++}>{label}</b>,
      );
    } else if (m[3] !== undefined) {
      out.push(<b key={k++}>{m[3]}</b>);
    } else if (m[4] !== undefined) {
      out.push(<Box key={k++} component="mark" sx={{ bgcolor: "warning.light", px: 0.3 }}>{m[4]}</Box>);
    } else if (m[5] !== undefined) {
      out.push(<Box key={k++} component="code" sx={{ bgcolor: "action.hover", px: 0.5, borderRadius: 0.5, fontSize: "0.85em" }}>{m[5]}</Box>);
    }
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export default function MarkdownLite({ text, onLink }: {
  text: string; onLink?: (target: string) => void;
}) {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  let key = 0;
  while (i < lines.length) {
    const line = lines[i];
    const callout = line.match(/^>\s*\[!(\w+)\]([+-]?)\s*(.*)$/i);
    if (callout) {
      const type = callout[1].toLowerCase();
      const title = callout[3].trim() || type[0].toUpperCase() + type.slice(1);
      const body: string[] = [];
      i++;
      while (i < lines.length && lines[i].startsWith(">")) {
        body.push(lines[i].replace(/^>\s?/, ""));
        i++;
      }
      blocks.push(
        <Box key={key++} sx={{ my: 1, pl: 1.5, py: 0.5, borderLeft: 3, borderColor: CALLOUT_COLOR[type] ?? "divider", bgcolor: "action.hover", borderRadius: 0.5 }}>
          <Typography variant="caption" sx={{ fontWeight: 700, color: CALLOUT_COLOR[type] ?? "text.primary", textTransform: "uppercase" }}>{title}</Typography>
          {body.filter((b) => b.trim()).map((b, j) => (
            <Typography key={j} variant="body2" sx={{ mt: 0.25 }}>{inline(b.replace(/^[-*]\s+/, "• "), onLink)}</Typography>
          ))}
        </Box>,
      );
      continue;
    }
    const h = line.match(/^(#{1,4})\s+(.*)$/);
    if (h) {
      const level = h[1].length;
      blocks.push(
        <Typography key={key++} variant={level <= 1 ? "h6" : "subtitle1"}
          sx={{ mt: level <= 1 ? 0.5 : 1.5, fontWeight: 700, fontSize: level >= 3 ? "0.95rem" : undefined }}>
          {inline(h[2], onLink)}
        </Typography>,
      );
      i++;
      continue;
    }
    const li = line.match(/^\s*[-*]\s+(.*)$/);
    if (li) {
      blocks.push(
        <Typography key={key++} variant="body2" component="li" sx={{ ml: 2 }}>{inline(li[1], onLink)}</Typography>,
      );
      i++;
      continue;
    }
    if (line.trim()) {
      blocks.push(<Typography key={key++} variant="body2" sx={{ my: 0.75 }}>{inline(line, onLink)}</Typography>);
    }
    i++;
  }
  return <Box>{blocks}</Box>;
}
