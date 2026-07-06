import { useEffect, useRef, useState } from "react";
import { Alert, Box, Button, Collapse, IconButton, Stack, Tooltip, Typography } from "@mui/material";
import PublicIcon from "@mui/icons-material/Public";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import FullscreenIcon from "@mui/icons-material/Fullscreen";
import InfoOutlinedIcon from "@mui/icons-material/InfoOutlined";
import { getUiConfig } from "../api/uiConfig";

const DEFAULT_KEPLER_URL = "http://localhost:8080";

/**
 * Kepler.gl "twin window" — embeds a locally-run kepler.gl container in an iframe for full
 * geospatial exploration. The "Full screen" button takes the map edge-to-edge (browser
 * Fullscreen API on the iframe wrapper); Esc restores. The info banner collapses so the map
 * owns the height by default.
 */
export default function KeplerPage() {
  const [url, setUrl] = useState(DEFAULT_KEPLER_URL);
  const [fs, setFs] = useState(false);
  const [showInfo, setShowInfo] = useState(false);
  const frameRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    getUiConfig().then((c: any) => setUrl(c.kepler_url || DEFAULT_KEPLER_URL)).catch(() => {});
  }, []);

  useEffect(() => {
    const onChange = () => setFs(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);

  function goFullscreen() {
    frameRef.current?.requestFullscreen?.();
  }

  return (
    <Box sx={{ height: "calc(100vh - 116px)", display: "flex", flexDirection: "column" }}>
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
        <PublicIcon color="primary" />
        <Typography variant="h5">Kepler.gl</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ flexGrow: 1 }}>
          Full kepler.gl exploration, embedded.
        </Typography>
        <Tooltip title="About this embed">
          <IconButton size="small" onClick={() => setShowInfo((v) => !v)}><InfoOutlinedIcon fontSize="small" /></IconButton>
        </Tooltip>
        <Button size="small" startIcon={<FullscreenIcon />} variant="contained" onClick={goFullscreen}>
          Full screen
        </Button>
        <Button size="small" endIcon={<OpenInNewIcon />} href={url} target="_blank" rel="noreferrer">
          Open in new tab
        </Button>
      </Stack>
      <Collapse in={showInfo}>
        <Alert severity="info" sx={{ mb: 1 }} onClose={() => setShowInfo(false)}>
          Embedding <b>{url}</b>. Run it locally with{" "}
          <code>docker run -p 8080:8080 -d krishnakhadka/keplergl:latest</code> (set{" "}
          <code>UPM_KEPLER_URL</code> to change). Tip: export a table from <b>Catalog</b> and drag the
          CSV into Kepler to explore it here.
        </Alert>
      </Collapse>
      <Box ref={frameRef} sx={{ flexGrow: 1, position: "relative", border: 1, borderColor: "divider", borderRadius: fs ? 0 : 1, overflow: "hidden", bgcolor: "background.default" }}>
        {fs && (
          <Typography variant="caption"
            sx={{ position: "absolute", top: 8, right: 12, zIndex: 2, px: 1, py: 0.25, borderRadius: 1, bgcolor: "rgba(0,0,0,0.6)", color: "#fff" }}>
            Press Esc to exit full screen
          </Typography>
        )}
        <iframe
          title="kepler.gl"
          src={url}
          style={{ width: "100%", height: "100%", border: 0 }}
          allow="clipboard-read; clipboard-write; fullscreen"
        />
      </Box>
    </Box>
  );
}
